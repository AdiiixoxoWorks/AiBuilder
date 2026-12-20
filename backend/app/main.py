"""FastAPI application: authenticated local API, WebSocket events and static web UI."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import __version__, planner
from .auth import CSRF_HEADER, SESSION_COOKIE, AuthManager, client_key
from .automation.base import PermissionMissingError, ScreenCaptureError
from .automation.controller import InputController
from .automation.fake import FakeBackend
from .automation.hotkey import GlobalHotkeyListener
from .automation.macos import MacOSBackend
from .chat import ChatService
from .config import AppConfig
from .db import Database
from .engine import DEFAULT_GENERAL, ConfirmationRequired, Engine, EngineError
from .events import EventHub
from . import materials as material_catalog
from . import blueprint as blueprint_contract
from .imaging import prepare_for_model, sha256_bytes, validate_image_bytes
from .models import (
    Approval,
    ApprovalDecision,
    AutoBuildConfig,
    BlueprintEditRequest,
    BlueprintGenerateRequest,
    BlueprintRegenerateRequest,
    CaptureTargetRequest,
    ChecklistProgressUpdate,
    ChatRequest,
    LocationCaptureRequest,
    TerrainEvaluateRequest,
    TerrainUpdateRequest,
    LookRequest,
    MaterialUpdateRequest,
    MovementStartRequest,
    PairRequest,
    PlanPatchRequest,
    PlanApproveRequest,
    PlanReviseRequest,
    ProjectCreate,
    ProjectUpdate,
    ProviderSettingsUpdate,
    ProviderTestRequest,
    RecoverRequest,
    ResumeRequest,
    ScreenshotRequest,
    SettingsUpdate,
    VoiceStateUpdate,
)
from .providers.base import ProviderError, ProviderNotConfigured, ProviderPrivacyError, ProviderRateLimit, ProviderResponseError, ProviderTimeout
from .providers.registry import ProviderRegistry
from .secrets import SecretStore
from .suggestions import SuggestionError, SuggestionService
from .util import dumps, new_id, now_iso, redact

API = "/api/v1"


# --------------------------------------------------------------------------- WS

class WSManager:
    def __init__(self, hub: EventHub, auth: AuthManager):
        self.hub = hub
        self.auth = auth
        self.connections: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._send_lock = asyncio.Lock()

    @property
    def count(self) -> int:
        return len(self.connections)

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        # Send hello before registering the socket so queued broadcasts cannot overtake it.
        await self._send(ws, {"type": "hello", "data": {"clients": len(self.connections) + 1, "ts": now_iso()}, "ts": now_iso()})
        self.connections.add(ws)
        self.hub.log(f"Live browser connected ({len(self.connections)} active).", level="info", category="system")
        await self._broadcast({"type": "presence", "data": {"clients": len(self.connections)}, "ts": now_iso()})

    async def disconnect(self, ws: WebSocket) -> None:
        was_present = ws in self.connections
        self.connections.discard(ws)
        if not was_present:
            return
        n = len(self.connections)
        if n == 0:
            self.hub.log(
                "Browser live connection lost (0 active). Automation will pause after the configured grace period unless a browser reconnects.",
                level="warn",
                category="safety",
            )
        else:
            self.hub.log(f"Live browser disconnected ({n} still active).", level="info", category="system")
        await self._broadcast({"type": "presence", "data": {"clients": n}, "ts": now_iso()})

    async def _send(self, ws: WebSocket, payload: dict[str, Any]) -> bool:
        try:
            async with self._send_lock:
                await ws.send_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
            return True
        except Exception:
            return False

    async def _broadcast(self, payload: dict[str, Any]) -> None:
        if not self.connections:
            return
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        dead: list[WebSocket] = []
        for ws in list(self.connections):
            try:
                async with self._send_lock:
                    await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.connections.discard(ws)

    async def broadcaster(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        while True:
            event = await queue.get()
            await self._broadcast(event)


# ------------------------------------------------------------------ app state

def create_app(config: AppConfig | None = None, *, backend=None, start_hotkey: bool = True) -> FastAPI:
    config = config or AppConfig.load()
    config.ensure_dirs()
    db = Database(config.db_path)

    # Choose backend: explicit argument > env-forced fake > stored setting > config default.
    stored_general = db.get_setting("general_settings", {}) or {}
    if backend is not None:
        gui_backend = backend
    elif config.backend == "fake":
        gui_backend = FakeBackend()
    elif stored_general.get("controller_backend") == "fake":
        gui_backend = FakeBackend()
    else:
        gui_backend = None

    hub = EventHub(db)
    origins = [
        f"http://127.0.0.1:{config.port}",
        f"http://localhost:{config.port}",
        f"http://[::1]:{config.port}",
        f"https://127.0.0.1:{config.port}",
        f"https://localhost:{config.port}",
        *config.dev_origins,
    ]
    auth = AuthManager(
        db,
        data_dir=config.data_dir,
        allowed_origins=origins,
        pairing_code=config.pairing_code,
        session_ttl_hours=config.pairing_ttl_hours,
    )
    secrets = SecretStore()
    providers = ProviderRegistry(db, secrets, config)
    controller_holder: dict[str, Any] = {}
    if gui_backend is None:
        gui_backend = MacOSBackend(fail_safe_callback=lambda: controller_holder["engine"].emergency_stop("PyAutoGUI fail-safe triggered") if "engine" in controller_holder else None)
    controller = InputController(gui_backend, config)
    ws_manager = WSManager(hub, auth)
    hotkey_state: dict[str, Any] = {"available": False, "label": GlobalHotkeyListener.display_name(config.hotkey), "error": "not started"}
    engine = Engine(
        db, hub, controller, config, providers,
        ws_clients_provider=lambda: ws_manager.count,
        hotkey_status=hotkey_state,
    )
    controller_holder["engine"] = engine
    suggestions = SuggestionService(db, hub, providers, engine)
    hotkey_listener: GlobalHotkeyListener | None = None

    def suggestion_hook(project_id: str, trigger: str) -> None:
        try:
            suggestions.evaluate(project_id, trigger=trigger, force=False)
        except Exception as exc:
            hub.log(f"Suggestion review skipped: {type(exc).__name__}: {str(exc)[:140]}", level="warn", category="suggestion", project_id=project_id, data={"trigger": trigger})

    engine.suggestion_hook = suggestion_hook

    transient: dict[str, Any] = {"provider_status": None, "voice_state": {"state": "idle", "detail": "", "updated_at": now_iso()}}

    async def start_tasks(app: FastAPI) -> None:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=4000)
        hub.bind_loop(loop, queue)
        ws_manager._loop = loop
        app.state.broadcaster = asyncio.create_task(ws_manager.broadcaster(queue), name="mcb-broadcaster")
        nonlocal hotkey_listener
        if start_hotkey:
            def on_hotkey() -> None:
                engine.emergency_stop("Global emergency hotkey pressed")
            hotkey_listener = GlobalHotkeyListener(config.hotkey, on_hotkey)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> Any:
        app.state.auth = auth
        app.state.db = db
        app.state.engine = engine
        app.state.ws_manager = ws_manager
        app.state.providers = providers
        app.state.suggestions = suggestions
        app.state.chat = ChatService(db, hub, providers, engine)
        app.state.config = config
        await start_tasks(app)
        try:
            yield
        finally:
            task = getattr(app.state, "broadcaster", None)
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            if hotkey_listener:
                hotkey_listener.stop()
            try:
                engine.shutdown()
            finally:
                db.close()

    app = FastAPI(lifespan=lifespan)

    @app.middleware("http")
    async def security_and_auth(request: Request, call_next):
        path = request.url.path
        public = path in (f"{API}/health", f"{API}/pair", f"{API}/session") or path == "/"
        if path.startswith(f"{API}/") and not public:
            try:
                request.state.auth = auth.context_from_request(
                    request, require_csrf=request.method.upper() not in ("GET", "HEAD", "OPTIONS")
                )
            except HTTPException as exc:
                response = JSONResponse({"detail": exc.detail, "code": "auth_error"}, status_code=exc.status_code)
                response.headers["Cache-Control"] = "no-store"
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.headers["X-Frame-Options"] = "DENY"
                response.headers["Referrer-Policy"] = "no-referrer"
                return response
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if path.startswith(f"{API}/") or path == "/":
            response.headers["Cache-Control"] = "no-store"
        if path == "/":
            response.headers.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'self'; object-src 'none'")
        return response

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        index_file = config.frontend_dist / "index.html"
        if not index_file.exists():
            index_file = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "index.html"
        if index_file.exists():
            return HTMLResponse(index_file.read_text(encoding="utf-8"))
        return HTMLResponse("<!doctype html><html><head><meta charset='utf-8'><title>Minecraft Builder AI</title></head><body><main><h1>Minecraft Builder AI</h1><p>Local controller is running. Open the built frontend to use the interface.</p></main></body></html>")

    # ---------------------------------------------------- running apps (for game app selector)
    @app.get(f"{API}/running-apps")
    def list_running_apps(request: Request) -> dict[str, Any]:
        auth.enforce_origin(request)
        ctx = auth.authenticate(request.cookies.get(SESSION_COOKIE))
        if ctx is None:
            raise HTTPException(status_code=401, detail="Not paired. Enter the pairing code from the controller.")
        apps = []
        try:
            from AppKit import NSWorkspace
            ws = NSWorkspace.sharedWorkspace()
            for a in ws.runningApplications():
                name = str(a.localizedName() or "")
                bundle = str(a.bundleIdentifier() or "")
                if name and name not in ("", "Unknown"):
                    apps.append({"name": name, "bundle_id": bundle})
        except Exception:
            pass
        # Deduplicate by name and sort.
        seen = set()
        unique = []
        for a in apps:
            if a["name"] not in seen:
                seen.add(a["name"])
                unique.append(a)
        unique.sort(key=lambda x: x["name"].lower())
        return {"apps": unique}

    # ---------------------------------------------------- pair/unpair
    @app.post(f"{API}/pair")
    def pair(request: Request, body: PairRequest) -> JSONResponse:
        auth.enforce_origin(request)
        token, ctx = auth.pair(body.code, body.device_name, client_key(request))
        hub.log(f"Browser paired as '{ctx.device_name}'.", level="success", category="system")
        payload = JSONResponse({"ok": True, "csrf_token": ctx.csrf_token, "csrf_header": CSRF_HEADER, "device_name": ctx.device_name})
        auth.set_session_cookie(payload, token)
        return payload

    @app.post(f"{API}/unpair")
    def unpair(request: Request) -> JSONResponse:
        ctx = request.state.auth
        auth.revoke(ctx)
        payload = JSONResponse({"ok": True})
        payload.delete_cookie(SESSION_COOKIE, path="/")
        hub.log("Browser session unpaired.", level="info", category="system")
        return payload

    # ---------------------------------------------------- health/session
    @app.get(f"{API}/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "local_only": True, "version": __version__}

    @app.get(f"{API}/session")
    def session_status(request: Request) -> dict[str, Any]:
        ctx = auth.authenticate(request.cookies.get(SESSION_COOKIE))
        if ctx is None:
            return {"authenticated": False}
        return {"authenticated": True, "csrf_token": ctx.csrf_token, "device_name": ctx.device_name}

    # ---------------------------------------------------- settings
    @app.get(f"{API}/settings")
    def get_settings() -> dict[str, Any]:
        return {
            "general": {**DEFAULT_GENERAL, **(db.get_setting("general_settings", {}) or {})},
            "provider": providers.public_settings(),
            "calibration": db.get_setting("controller_calibration", {}) or {},
            "auto_build": engine.auto_build_config(),
            "controller": {"backend": gui_backend.name, "simulated": gui_backend.simulated, "game_app_names": list(config.game_app_names), "hotkey": engine.hotkey_status},
        }

    @app.patch(f"{API}/settings")
    def update_settings(request: Request, body: SettingsUpdate) -> dict[str, Any]:
        auth.enforce_origin(request)
        current = {**DEFAULT_GENERAL, **(db.get_setting("general_settings", {}) or {})}
        current.update(body.model_dump(exclude_unset=True, exclude_none=True))
        db.set_setting("general_settings", current)
        return {"ok": True, "general": current}

    @app.get(f"{API}/settings/providers")
    def get_provider_settings() -> dict[str, Any]:
        return providers.public_settings()

    @app.patch(f"{API}/settings/providers")
    def update_provider_settings(request: Request, body: ProviderSettingsUpdate) -> dict[str, Any]:
        auth.enforce_origin(request)
        return providers.update(body)

    @app.get(f"{API}/providers")
    def get_providers() -> dict[str, Any]:
        return {"provider": providers.public_settings()}

    @app.patch(f"{API}/providers")
    def update_providers(request: Request, body: ProviderSettingsUpdate) -> dict[str, Any]:
        auth.enforce_origin(request)
        return {"ok": True, "provider": providers.update(body)}

    @app.post(f"{API}/providers/test")
    def provider_test(request: Request, body: ProviderTestRequest) -> dict[str, Any]:
        auth.enforce_origin(request)
        return providers.test(body.provider_id)

    # ---------------------------------------------------- bootstrap
    def _app_info() -> dict[str, Any]:
        return {
            "name": "Minecraft Builder AI",
            "version": __version__,
            "backend": gui_backend.name,
            "simulated": gui_backend.simulated,
            "local_only": True,
            "game_app_names": list(config.game_app_names),
            "hotkey": engine.hotkey_status,
        }

    def _public_screenshot(shot: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in shot.items() if k != "path"}

    def _default_survey(project_id: str) -> dict[str, Any]:
        return {
            "project_id": project_id,
            "observations": [],
            "protected_areas": [],
            "location": None,
            "footprint_origin": None,
            "max_cut": 0,
            "max_fill": None,
            "floor_offset": 1,
            "strategy": "stepped_fill",
            "updated_at": None,
        }

    def _project_summary(project: dict[str, Any]) -> dict[str, Any]:
        pid = project["id"]
        plan = db.get_project_plan(pid)
        steps = [s for s in (plan or {}).get("steps", []) if s.get("action")]
        jobs = db.list_jobs(pid, 20)
        bp = db.get_latest_blueprint(pid)
        return {
            **project,
            "plan_id": (plan or {}).get("id"),
            "plan_status": (plan or {}).get("status"),
            "plan_title": (plan or {}).get("title"),
            "plan_version": (plan or {}).get("version"),
            "steps_total": len(steps),
            "steps_completed": sum(1 for s in steps if s.get("status") == "completed"),
            "materials_ready": bool((plan or {}).get("materials_ready")),
            "latest_job": jobs[0] if jobs else None,
            "blueprint_version": bp.get("version") if bp else None,
            "construction_mode": bp.get("construction_mode") if bp else None,
        }

    def _project_detail(project: dict[str, Any]) -> dict[str, Any]:
        pid = project["id"]
        plan = db.get_project_plan(pid)
        jobs = db.list_jobs(pid, 20)
        latest_job = jobs[0] if jobs else None
        active_job = next((j for j in jobs if j.get("status") in ("running", "waiting_approval", "paused")), None)
        approvals = db.list_approvals(project_id=pid, limit=50)
        pending = db.list_approvals(project_id=pid, status="pending", limit=50)
        checkpoints = db.list_checkpoints(project_id=pid, limit=25)
        screenshots = [_public_screenshot(s) for s in db.list_screenshots(project_id=pid, limit=30)]
        bp = db.get_latest_blueprint(pid)
        terrain = db.get_terrain_survey(pid) or _default_survey(pid)
        recovery = None
        if latest_job and latest_job.get("status") in ("interrupted", "paused"):
            try:
                recovery = engine.recovery_info(latest_job["id"])
            except Exception:
                recovery = None
        reasons: list[str] = []
        if not plan:
            reasons.append("Generate a plan first.")
        elif plan.get("status") != "approved":
            reasons.append("The plan must be approved first.")
        if plan and plan.get("mode") != project.get("mode"):
            reasons.append("Project mode changed after the plan was generated.")
        if plan and project.get("mode") == "survival" and not plan.get("materials_ready"):
            reasons.append("Survival materials are not marked ready.")
        if engine.state == "stopped":
            reasons.append("Emergency stop is latched. Reset the stop first.")
        if engine.state in ("running", "waiting_approval"):
            reasons.append("A job is already active.")
        return {
            "project": project,
            "plan": plan,
            "images": db.list_project_images(pid),
            "suggestions": db.list_suggestions(pid, 30),
            "chat": db.list_chat(pid, 100),
            "approvals": approvals,
            "pending_approvals": pending,
            "jobs": jobs,
            "latest_job": latest_job,
            "active_job": active_job,
            "checkpoints": checkpoints,
            "latest_checkpoint": checkpoints[0] if checkpoints else None,
            "screenshots": screenshots,
            "latest_inventory_observation": db.latest_inventory_observation(pid),
            "recovery": recovery,
            "can_start": {"allowed": not reasons, "reasons": reasons},
            "blueprint": bp,
            "blueprints": db.list_blueprint_summaries(pid, 30),
            "terrain": terrain,
        }

    @app.get(f"{API}/bootstrap")
    def api_bootstrap(request: Request, project_id: str | None = None) -> dict[str, Any]:
        projects = [_project_summary(p) for p in db.list_projects()]
        selected = db.get_project(project_id) if project_id else (db.list_projects()[0] if db.list_projects() else None)
        detail = _project_detail(selected) if selected else None
        general = {**DEFAULT_GENERAL, **(db.get_setting("general_settings", {}) or {})}
        latest_shot = None
        if selected:
            shot = db.latest_screenshot(project_id=selected["id"])
            latest_shot = _public_screenshot(shot) if shot else None
        return {
            "app": _app_info(),
            "version": __version__,
            "session": {"authenticated": True, "device_name": request.state.auth.device_name},
            "projects": projects,
            "active_project": detail,
            "project": selected,
            "plan": detail["plan"] if detail else None,
            "provider": providers.public_settings(),
            "general": general,
            "settings": {
                "general": general,
                "provider": providers.public_settings(),
                "calibration": db.get_setting("controller_calibration", {}) or {},
                "controller": {"backend": gui_backend.name, "simulated": gui_backend.simulated, "game_app_names": list(config.game_app_names), "hotkey": engine.hotkey_status},
                "app": _app_info(),
            },
            "controller": engine.status(),
            "logs": db.list_logs(project_id=selected["id"] if selected else None, limit=100),
            "jobs": db.list_jobs(limit=30),
            "voice_state": transient["voice_state"],
            "screenshots_latest": latest_shot,
        }

    # ---------------------------------------------------- projects
    @app.get(f"{API}/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": [_project_summary(p) for p in db.list_projects()]}

    @app.post(f"{API}/projects")
    def create_project(request: Request, body: ProjectCreate) -> dict[str, Any]:
        now = now_iso()
        project = {
            "id": new_id("prj"),
            **body.model_dump(),
            "current_plan_id": None,
            "created_at": now,
            "updated_at": now,
        }
        db.create_project(project)
        hub.log("Project created: " + project["name"], level="success", category="project", project_id=project["id"])
        return {"ok": True, "project": project}

    @app.get(f"{API}/projects/{'{project_id}'}")
    def get_project(project_id: str) -> dict[str, Any]:
        project = db.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        return _project_detail(project)

    @app.patch(f"{API}/projects/{'{project_id}'}")
    def update_project(project_id: str, body: ProjectUpdate) -> dict[str, Any]:
        if not db.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        db.update_project(project_id, body.model_dump(exclude_unset=True, exclude_none=True))
        return {"ok": True, "project": db.get_project(project_id)}

    @app.delete(f"{API}/projects/{'{project_id}'}")
    def delete_project(project_id: str) -> dict[str, Any]:
        if not db.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        db.delete_project(project_id)
        return {"ok": True}

    @app.put(f"{API}/settings/calibration")
    def update_calibration(request: Request, body: dict[str, Any]) -> dict[str, Any]:
        auth.enforce_origin(request)
        current = db.get_setting("controller_calibration", {}) or {}
        name = body.get("name")
        x, y = body.get("x"), body.get("y")
        if name not in ("creative_search", "creative_first_result"):
            raise HTTPException(status_code=400, detail="Unknown calibration point")
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)) or not (0 <= x <= 1 and 0 <= y <= 1):
            raise HTTPException(status_code=400, detail="Calibration coordinates must be between 0 and 1")
        current[name] = {"x": float(x), "y": float(y)}
        db.set_setting("controller_calibration", current)
        return {"ok": True, "calibration": current}

    # ---------------------------------------------------- plan lifecycle
    def require_project(project_id: str) -> dict[str, Any]:
        project = db.get_project(project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        return project

    def require_plan(project_id: str) -> dict[str, Any]:
        plan = db.get_project_plan(project_id)
        if not plan:
            raise HTTPException(status_code=409, detail="Generate a plan before continuing")
        return plan

    def _project_has_active_job(project_id: str) -> bool:
        if engine.state in ("running", "waiting_approval") or (engine.state == "paused" and engine.job_id):
            active = db.get_job(engine.job_id) if engine.job_id else None
            if active and active.get("project_id") == project_id:
                return True
        return any(j.get("project_id") == project_id and j.get("status") in ("running", "waiting_approval") for j in db.list_jobs(project_id, 10))

    def _persist_blueprint(project_id: str, bp: dict[str, Any], plan=None) -> dict[str, Any]:
        bp["project_id"] = project_id
        if plan is not None:
            bp["source_plan_id"] = plan.id
            plan.blueprint_id = bp["blueprint_id"]
            plan.blueprint_version = int(bp.get("version", 1))
            plan.blueprint_hash = bp.get("design_hash")
        db.save_blueprint(bp)
        # Keep saved gathering progress valid for the new blueprint totals.
        db.prune_checklist_progress(
            project_id,
            {str(m["material_id"]): int(m["count"]) for m in bp.get("material_totals", []) if m.get("material_id")},
        )
        hub.publish("blueprint", {"project_id": project_id, "blueprint_id": bp["blueprint_id"], "version": bp.get("version"), "status": bp.get("status")})
        return bp

    @app.post(f"{API}/projects/{'{project_id}'}/plan/generate")
    def generate_project_plan(project_id: str) -> dict[str, Any]:
        project = require_project(project_id)
        if _project_has_active_job(project_id):
            raise HTTPException(status_code=409, detail="Pause or stop the active job before regenerating.", headers={"X-Error-Code": "job_active"})
        images = db.list_project_images(project_id)
        version = db.next_blueprint_version(project_id)
        bp_out: dict[str, Any] = {}
        try:
            plan = planner.generate_plan(
                project, images, provider_registry=providers, log=hub.log,
                blueprint_version=version, blueprint_out=bp_out,
            )
        except (ValueError, ProviderError) as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": getattr(exc, "code", "plan_error")})
        if bp_out:
            _persist_blueprint(project_id, bp_out, plan)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        hub.log(
            f"Draft plan generated from validated blueprint v{plan.blueprint_version} ({bp_out.get('block_count', 0)} blocks).",
            level="success", category="plan", project_id=project_id,
            data={"plan_id": plan.id, "blueprint_id": plan.blueprint_id, "blueprint_version": plan.blueprint_version},
        )
        hub.publish("plan", {"project_id": project_id, "plan_id": plan.id, "version": plan.version, "reason": "generated"})
        return {"ok": True, "plan": data, "blueprint": bp_out or None}

    @app.get(f"{API}/projects/{'{project_id}'}/plan")
    def get_project_plan(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        plan = db.get_project_plan(project_id)
        if not plan:
            raise HTTPException(status_code=404, detail="Plan not found")
        return {"plan": plan}

    @app.patch(f"{API}/projects/{'{project_id}'}/plan")
    def patch_project_plan(project_id: str, body: PlanPatchRequest) -> dict[str, Any]:
        require_project(project_id)
        if _project_has_active_job(project_id):
            raise HTTPException(status_code=409, detail="Pause or stop the active job before changing the plan.", headers={"X-Error-Code": "job_active"})
        raw = require_plan(project_id)
        version = db.next_blueprint_version(project_id)
        bp_out: dict[str, Any] = {}
        try:
            plan = planner.patch_plan_fields(
                planner.Plan.model_validate(raw), body.model_dump(exclude_unset=True, exclude_none=True),
                blueprint_out=bp_out, blueprint_version=version,
            )
        except (ValueError, TypeError, blueprint_contract.BlueprintValidationError) as exc:
            raise HTTPException(status_code=422, detail=str(exc), headers={"X-Error-Code": "plan_invalid"})
        if bp_out:
            _persist_blueprint(project_id, bp_out, plan)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        return {"ok": True, "plan": data, "blueprint": bp_out or None}

    @app.post(f"{API}/projects/{'{project_id}'}/plan/revise")
    def revise_project_plan(project_id: str, body: PlanReviseRequest) -> dict[str, Any]:
        require_project(project_id)
        if _project_has_active_job(project_id):
            raise HTTPException(status_code=409, detail="Pause or stop the active job before revising the plan.", headers={"X-Error-Code": "job_active"})
        raw = require_plan(project_id)
        version = db.next_blueprint_version(project_id)
        bp_out: dict[str, Any] = {}
        try:
            plan = planner.revise_plan(
                planner.Plan.model_validate(raw), body.instruction,
                blueprint_out=bp_out, blueprint_version=version,
            )
        except (ValueError, ProviderError, blueprint_contract.BlueprintValidationError) as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": getattr(exc, "code", "plan_error")})
        if bp_out:
            _persist_blueprint(project_id, bp_out, plan)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        return {"ok": True, "plan": data, "blueprint": bp_out or None}

    def _approve_plan_for_project(project_id: str, note: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
        require_project(project_id)
        raw = db.get_project_plan(project_id)
        if not raw:
            raise HTTPException(status_code=409, detail="Generate a plan before approving", headers={"X-Error-Code": "plan_missing"})
        model = planner.Plan.model_validate(raw)
        bp = db.get_latest_blueprint(project_id)
        if model.blueprint_id:
            if not bp:
                raise HTTPException(status_code=409, detail="The plan references a blueprint that is not saved. Regenerate the blueprint.", headers={"X-Error-Code": "blueprint_missing"})
            if bp["blueprint_id"] != model.blueprint_id or bp.get("design_hash") != model.blueprint_hash:
                raise HTTPException(
                    status_code=409,
                    detail="The blueprint changed after this plan was built. Regenerate or edit the plan, review the new blueprint, then approve again.",
                    headers={"X-Error-Code": "blueprint_stale"},
                )
            errors = bp.get("validation_errors") or []
            if errors:
                raise HTTPException(status_code=409, detail="Blueprint validation errors must be resolved first: " + "; ".join(errors[:4]), headers={"X-Error-Code": "blueprint_invalid"})
        plan = planner.approve_plan(model, approved_by=request_device_name(), note=note)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        if bp:
            bp["status"] = "approved"
            bp["approved_at"] = now_iso()
            db.save_blueprint(bp)
        hub.log(
            "Plan" + (f" and blueprint v{bp.get('version')}" if bp else "") + " approved by the local user.",
            level="success", category="approval", project_id=project_id,
            data={"blueprint_id": plan.blueprint_id, "blueprint_version": plan.blueprint_version},
        )
        return data, bp

    @app.post(f"{API}/projects/{'{project_id}'}/plan/approve")
    def approve_project_plan(project_id: str, body: PlanApproveRequest) -> dict[str, Any]:
        data, bp = _approve_plan_for_project(project_id, body.note)
        return {"ok": True, "plan": data, "blueprint": bp}

    def request_device_name() -> str:
        return "local user"

    @app.patch(f"{API}/projects/{'{project_id}'}/materials/{'{requirement_id}'}")
    def update_material(project_id: str, requirement_id: str, body: MaterialUpdateRequest) -> dict[str, Any]:
        require_project(project_id)
        raw = require_plan(project_id)
        plan = planner.Plan.model_validate(raw)
        item = next((m for m in plan.materials if m.id == requirement_id), None)
        if item is None:
            raise HTTPException(status_code=404, detail="Material requirement not found")
        patch = body.model_dump(exclude_unset=True, exclude_none=True)
        if "substitute_material_id" in patch:
            old_material = item.material_id.replace("minecraft:", "")
            plan = planner.apply_material_substitute(plan, requirement_id, patch["substitute_material_id"], patch.get("substitute_name", patch["substitute_material_id"]))
            new_material = patch["substitute_material_id"].replace("minecraft:", "")
            bp_latest = db.get_latest_blueprint(project_id)
            if bp_latest and new_material in material_catalog.CATALOG:
                try:
                    version = db.next_blueprint_version(project_id)
                    new_bp = blueprint_contract.edit_blueprint(
                        bp_latest, replace_material={old_material: new_material}, version=version,
                        source_plan_id=plan.id,
                    )
                    _persist_blueprint(project_id, new_bp, plan)
                    plan.palette = planner._palette_for_blueprint(new_bp, plan.palette)
                    plan.steps = planner._build_steps_from_blueprint(
                        planner._phase_defs_for(plan.mode, plan.dimensions, plan.construction_mode),
                        plan.palette, new_bp, plan.mode, plan.dimensions,
                    )
                except blueprint_contract.BlueprintValidationError as exc:
                    hub.log(f"Blueprint material sync skipped: {exc}", level="warn", category="blueprint", project_id=project_id)
        else:
            item = next(m for m in plan.materials if m.id == requirement_id)
            for field in ("user_confirmed", "visually_confirmed", "estimated_quantity", "blocked_reason"):
                if field in patch:
                    setattr(item, field, patch[field])
            if patch.get("clear_blocked"):
                item.blocked_reason = None
            confirmed = max(item.user_confirmed or 0, item.visually_confirmed or 0)
            item.confirmed_quantity = confirmed
            item.remaining = max(0, item.required - confirmed)
            item.status = "Ready" if item.remaining == 0 else ("Blocked" if item.blocked_reason else "Needed")
            planner.recompute_plan_materials(plan.materials, plan.mode)
            if plan.status == "approved":
                planner.unapprove_plan(plan)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        return {"ok": True, "plan": data}

    # ---------------------------------------------------- validated voxel blueprint API
    def _provider_failure(exc: Exception) -> HTTPException:
        if isinstance(exc, (ProviderNotConfigured, ProviderPrivacyError)):
            status = 400
        elif isinstance(exc, ProviderRateLimit):
            status = 429
        elif isinstance(exc, ProviderTimeout):
            status = 504
        elif isinstance(exc, ProviderResponseError):
            status = 502
        else:
            status = 502
        return HTTPException(status_code=status, detail=str(exc), headers={"X-Error-Code": getattr(exc, "code", "provider_error")})

    def _load_survey(project_id: str) -> dict[str, Any]:
        return db.get_terrain_survey(project_id) or _default_survey(project_id)

    def _apply_plan_from_blueprint(plan_raw: dict[str, Any], new_bp: dict[str, Any], *, source: str, summary: str) -> dict[str, Any]:
        plan_model = planner.Plan.model_validate(plan_raw)
        revised = planner.apply_blueprint_to_plan(plan_model, new_bp, source=source, summary=summary)
        data = revised.model_dump(mode="json")
        db.save_plan(data)
        hub.publish("plan", {"project_id": revised.project_id, "plan_id": revised.id, "version": revised.version, "reason": source})
        return data

    @app.get(f"{API}/projects/{'{project_id}'}/blueprint")
    def get_blueprint(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        saved = db.get_latest_blueprint(project_id)
        if not saved:
            raise HTTPException(status_code=404, detail="Blueprint not found", headers={"X-Error-Code": "blueprint_missing"})
        return {"blueprint": saved}

    @app.get(f"{API}/projects/{'{project_id}'}/blueprints")
    def list_blueprints(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        return {"blueprints": db.list_blueprint_summaries(project_id, 50), "latest": db.get_latest_blueprint(project_id)}

    @app.get(f"{API}/projects/{'{project_id}'}/blueprints/{'{blueprint_id}'}")
    def get_blueprint_snapshot(project_id: str, blueprint_id: str) -> dict[str, Any]:
        require_project(project_id)
        snapshot = db.get_blueprint(blueprint_id)
        if not snapshot or snapshot.get("project_id") != project_id:
            raise HTTPException(status_code=404, detail="Blueprint version not found", headers={"X-Error-Code": "blueprint_missing"})
        return {"blueprint": snapshot}

    @app.post(f"{API}/projects/{'{project_id}'}/blueprint/generate")
    def generate_blueprint_endpoint(project_id: str, body: BlueprintGenerateRequest) -> dict[str, Any]:
        project = require_project(project_id)
        if _project_has_active_job(project_id):
            raise HTTPException(status_code=409, detail="Pause or stop the active job before regenerating the blueprint.", headers={"X-Error-Code": "job_active"})
        images = db.list_project_images(project_id)
        mode = body.construction_mode
        orientation = (body.orientation or body.front or "south").lower()
        if orientation not in blueprint_contract.ORIENTATIONS:
            raise HTTPException(status_code=400, detail="orientation must be north, south, east, or west", headers={"X-Error-Code": "blueprint_invalid"})
        # Dimensions, origin and bounds.
        try:
            if body.dimensions is not None:
                dims = body.dimensions.model_dump()
            else:
                dims = {
                    "width": int(body.width or project["footprint_w"]),
                    "depth": int(body.depth or project["footprint_d"]),
                    "height": int(body.height or project["height"]),
                }
            origin = {"x": 0, "y": 0, "z": 0}
            effective_bounds: dict[str, Any] | None = None
            bounds_locked = False
            if body.corner_a is not None or body.corner_b is not None:
                if body.corner_a is None or body.corner_b is None:
                    raise blueprint_contract.BlueprintValidationError("corner_a and corner_b must both be provided")
                if mode == "terrain":
                    raise blueprint_contract.BlueprintValidationError("Exact corners cannot be combined with Terrain-Adaptive Mode")
                bounds = blueprint_contract.normalize_bounds(body.corner_a.model_dump(), body.corner_b.model_dump())
                dims, origin, effective_bounds = blueprint_contract.dimensions_from_bounds(
                    bounds, orientation, height_override=body.height_override
                )
                bounds_locked = True
            else:
                if body.height_override is not None:
                    if not 3 <= body.height_override <= blueprint_contract.MAX_HEIGHT:
                        raise blueprint_contract.BlueprintValidationError("height_override must be between 3 and 40")
                    dims["height"] = body.height_override
                blueprint_contract.validate_blueprint(
                    dimensions=dims,
                    blocks=[{"x": 0, "y": 0, "z": 0, "material_id": "stone_bricks"}],
                    origin=origin, orientation=orientation, require_non_empty=False,
                )
        except (blueprint_contract.BlueprintValidationError, TypeError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})

        # Terrain-Adaptive options.
        terrain_params: dict[str, Any] | None = None
        if mode == "terrain":
            survey = _load_survey(project_id)
            terrain_opts = body.terrain.model_dump(exclude_none=True) if body.terrain else {}
            merged = {**survey, **{k: v for k, v in terrain_opts.items() if k != "orientation"}}
            if terrain_opts.get("orientation") and not (body.orientation or body.front):
                orientation = str(terrain_opts["orientation"]).lower()
            observations = blueprint_contract.validate_observations(merged.get("observations") or [])
            if not observations:
                raise HTTPException(
                    status_code=400,
                    detail="Terrain-Adaptive Mode needs a terrain survey first. Add observed cells around the build location.",
                    headers={"X-Error-Code": "terrain_survey_required"},
                )
            protected = blueprint_contract.validate_protected_areas(merged.get("protected_areas") or [])
            footprint_origin = merged.get("footprint_origin")
            if not footprint_origin:
                loc = merged.get("location") or {}
                if isinstance(loc, dict) and isinstance(loc.get("x"), int) and isinstance(loc.get("z"), int):
                    span_x, span_z = (dims["depth"], dims["width"]) if orientation in ("east", "west") else (dims["width"], dims["depth"])
                    footprint_origin = {"x": int(loc["x"]) - span_x // 2, "z": int(loc["z"]) - span_z // 2}
            if not footprint_origin:
                raise HTTPException(
                    status_code=400,
                    detail="Select or enter a build location / footprint origin before generating a terrain-adaptive blueprint.",
                    headers={"X-Error-Code": "terrain_location_required"},
                )
            origin = {"x": int(footprint_origin["x"]), "y": 0, "z": int(footprint_origin["z"])}
            terrain_params = {
                "observations": observations,
                "protected_areas": protected,
                "footprint_origin": footprint_origin,
                "max_cut": int(merged.get("max_cut", 0) or 0),
                "max_fill": merged.get("max_fill"),
                "floor_offset": int(merged.get("floor_offset", 1)),
                "strategy": str(merged.get("strategy") or "stepped_fill"),
            }

        # Optional AI proposal (validated as untrusted input).
        variant: str | None = body.variant
        style_options: dict[str, Any] = {}
        if body.roof_style:
            style_options["roof_style"] = body.roof_style
        if body.detail:
            style_options["detail"] = body.detail
        palette_override: list[Any] | None = list(body.palette) if body.palette else None
        uncertainties_extra: list[str] = []
        provider_used = "deterministic"
        blocks_override: list[dict[str, Any]] | None = None
        if body.use_ai:
            prompt_text = (body.description or project.get("description") or "").strip() or "Minecraft house"
            prompt_palette = palette_override or planner.parse_preferred_palette(project.get("palette_pref", ""))
            image_payload: list[tuple[bytes, str]] = []
            provider_obj = None
            try:
                provider_obj = providers.get_provider()
            except ProviderError as exc:
                raise _provider_failure(exc)
            if images and getattr(provider_obj, "supports_vision", False):
                settings_now = providers.settings()
                if getattr(provider_obj, "is_external", False) and not settings_now.get("allow_external_images", False):
                    raise HTTPException(
                        status_code=400,
                        detail="External image sharing is disabled. Enable it on the AI Providers page if you accept that reference images will be sent to that provider, or generate without images.",
                        headers={"X-Error-Code": "provider_privacy_blocked"},
                    )
                for img in images[:2]:
                    try:
                        raw_bytes = Path(img["path"]).read_bytes()
                        prepared, mime = prepare_for_model(raw_bytes)
                        image_payload.append((prepared, mime))
                    except Exception:
                        continue
            try:
                proposal, meta = blueprint_contract.propose_with_provider(
                    providers, prompt=prompt_text, dimensions=dims,
                    palette=prompt_palette, images=image_payload or None,
                    extra=f"Style: {body.style or project.get('style') or ''}. Front faces {orientation}.",
                )
            except ProviderError as exc:
                raise _provider_failure(exc)
            except blueprint_contract.BlueprintValidationError as exc:
                raise HTTPException(status_code=400, detail=f"The AI response was not a valid blueprint proposal: {exc}", headers={"X-Error-Code": "blueprint_ai_invalid"})
            except (ValueError, TypeError) as exc:
                raise HTTPException(status_code=502, detail=f"The AI provider returned malformed data: {exc}", headers={"X-Error-Code": "provider_bad_response"})
            variant = variant or proposal["variant"]
            style_options.setdefault("roof_style", proposal["roof_style"])
            style_options.setdefault("detail", proposal["detail"])
            if proposal["palette"]:
                palette_override = palette_override or proposal["palette"]
            uncertainties_extra.extend(proposal["uncertainties"])
            uncertainties_extra.append(
                f"AI proposal from {meta['provider']} ({meta['model']}), confidence {proposal['confidence']:.2f}. Voxels were validated by code before preview."
            )
            provider_used = f"{meta['provider']} ({meta['model']})"
            if proposal["blocks"]:
                blocks_override = proposal["blocks"]

        project_for_plan = dict(project)
        if body.description:
            project_for_plan["description"] = body.description
        version = db.next_blueprint_version(project_id)
        bp_out: dict[str, Any] = {}
        try:
            plan = planner.generate_plan(
                project_for_plan, images, provider_registry=providers, log=hub.log,
                orientation=orientation, construction_mode=mode,
                origin=origin, bounds=effective_bounds if bounds_locked else None,
                dimensions=dims,
                variant_override=variant, palette_override=palette_override,
                style_options=style_options, terrain=terrain_params,
                uncertainties_extra=uncertainties_extra, provider_used=provider_used,
                blueprint_version=version, blocks_override=blocks_override, blueprint_out=bp_out,
            )
        except blueprint_contract.BlueprintValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})
        except ProviderError as exc:
            raise _provider_failure(exc)
        if bounds_locked and effective_bounds is not None:
            bp_out["generation"]["bounds_locked"] = True
            bp_out["bounds_locked"] = True
        plan.blueprint_meta["bounds_locked"] = bounds_locked
        _persist_blueprint(project_id, bp_out, plan)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        hub.log(
            f"Blueprint v{bp_out.get('version')} generated in {mode} mode: {bp_out.get('block_count')} blocks, front {orientation}.",
            level="success", category="blueprint", project_id=project_id,
            data={"blueprint_id": bp_out.get("blueprint_id"), "version": bp_out.get("version"), "construction_mode": mode, "orientation": orientation, "block_count": bp_out.get("block_count"), "provider": provider_used},
        )
        hub.publish("plan", {"project_id": project_id, "plan_id": plan.id, "version": plan.version, "reason": "blueprint_generated"})
        return {"ok": True, "plan": data, "blueprint": bp_out}

    @app.put(f"{API}/projects/{'{project_id}'}/blueprint")
    def save_blueprint(project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Validate and persist an externally supplied voxel blueprint as a new version."""
        require_project(project_id)
        if _project_has_active_job(project_id):
            raise HTTPException(status_code=409, detail="Pause or stop the active job before replacing the blueprint.", headers={"X-Error-Code": "job_active"})
        try:
            dimensions = body.get("dimensions")
            blocks = body.get("blocks")
            corner_a = body.get("corner_a")
            corner_b = body.get("corner_b")
            orientation = str(body.get("front", body.get("orientation", "south"))).lower()
            origin = body.get("origin")
            bounds = body.get("bounds")
            height_override = body.get("height_override")
            if corner_a is not None or corner_b is not None:
                if not isinstance(corner_a, dict) or not isinstance(corner_b, dict):
                    raise blueprint_contract.BlueprintValidationError("corner_a and corner_b must both be coordinate objects")
                raw_bounds = blueprint_contract.normalize_bounds(corner_a, corner_b)
                dimensions, origin, bounds = blueprint_contract.dimensions_from_bounds(raw_bounds, orientation, height_override=height_override)
            if not isinstance(blocks, list):
                raise blueprint_contract.BlueprintValidationError("blocks must be a list")
            if not isinstance(dimensions, dict):
                raise blueprint_contract.BlueprintValidationError("dimensions must be provided")
            version = db.next_blueprint_version(project_id)
            palette = blueprint_contract.normalize_palette(body.get("palette") or [], str(body.get("variant") or "house"))
            if not palette:
                role_guess = []
                for b in blocks[:4000]:
                    if isinstance(b, dict) and isinstance(b.get("material_id"), str) and isinstance(b.get("role"), str):
                        role_guess.append({"material_id": b["material_id"], "role": b["role"]})
                    if len(role_guess) >= 9:
                        break
                palette = blueprint_contract.normalize_palette(role_guess, str(body.get("variant") or "house"))
            generation = {
                "kind": "imported",
                "dimensions": {k: int(dimensions[k]) for k in ("width", "height", "depth") if k in dimensions},
                "variant": str(body.get("variant") or "house"),
                "palette": palette,
                "orientation": orientation,
                "origin": origin or {"x": 0, "y": 0, "z": 0},
                "bounds": bounds,
                "style_options": {},
                "construction_mode": "exact",
                "terrain": None,
            }
            imported = blueprint_contract.finalize_blueprint(
                blocks=blocks, dimensions=dimensions, origin=origin or {"x": 0, "y": 0, "z": 0},
                orientation=orientation, bounds=bounds, palette=palette,
                variant=str(body.get("variant") or "house"), construction_mode="exact",
                generation=generation, uncertainties=["Blueprint was imported through the API and validated by code."],
                project_id=project_id, version=version, provider_used="imported",
            )
            imported["generation"]["dimensions"] = imported["dimensions"]
        except (blueprint_contract.BlueprintValidationError, TypeError, AttributeError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})
        plan_raw = db.get_project_plan(project_id)
        _persist_blueprint(project_id, imported)
        plan_data = _apply_plan_from_blueprint(plan_raw, imported, source="blueprint import", summary="Imported blueprint validated.") if plan_raw else None
        hub.log(f"Voxel blueprint v{version} validated and saved ({imported['block_count']} blocks).", level="success", category="blueprint", project_id=project_id, data={"block_count": imported["block_count"], "orientation": orientation})
        return {"ok": True, "blueprint": imported, "plan": plan_data}

    @app.post(f"{API}/projects/{'{project_id}'}/blueprint/validate")
    def validate_blueprint(project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Validate without saving or replacing the current blueprint."""
        require_project(project_id)
        try:
            dimensions = body.get("dimensions")
            blocks = body.get("blocks")
            orientation = str(body.get("front", body.get("orientation", "south"))).lower()
            origin = body.get("origin")
            validated = blueprint_contract.validate_blueprint(
                dimensions=dimensions, blocks=blocks, origin=origin, orientation=orientation,
            )
        except (blueprint_contract.BlueprintValidationError, TypeError, AttributeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})
        return {"ok": True, "valid": True, "blueprint": validated}

    @app.patch(f"{API}/projects/{'{project_id}'}/blueprint")
    def edit_blueprint_endpoint(project_id: str, body: BlueprintEditRequest) -> dict[str, Any]:
        project = require_project(project_id)
        if _project_has_active_job(project_id):
            raise HTTPException(status_code=409, detail="Pause or stop the active job before editing the blueprint.", headers={"X-Error-Code": "job_active"})
        current = db.get_latest_blueprint(project_id)
        if not current:
            raise HTTPException(status_code=404, detail="Blueprint not found", headers={"X-Error-Code": "blueprint_missing"})
        plan_raw = db.get_project_plan(project_id)
        version = db.next_blueprint_version(project_id)
        try:
            new_bp = blueprint_contract.edit_blueprint(
                current,
                add_blocks=[b.model_dump(exclude_none=True) for b in body.add_blocks],
                remove_blocks=[b.model_dump(exclude_none=True) for b in body.remove_blocks],
                set_blocks=[b.model_dump(exclude_none=True) for b in body.set_blocks],
                replace_material=body.replace_material,
                dimensions=body.dimensions.model_dump() if body.dimensions else None,
                orientation=body.orientation,
                palette=body.palette,
                version=version,
                source_plan_id=plan_raw["id"] if plan_raw else None,
            )
        except blueprint_contract.BlueprintValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})
        new_bp["project_id"] = project_id
        if (current.get("generation") or {}).get("bounds_locked") or current.get("bounds_locked"):
            new_bp["generation"]["bounds_locked"] = True
            new_bp["bounds_locked"] = True
        _persist_blueprint(project_id, new_bp)
        plan_data = None
        if plan_raw:
            plan_data = _apply_plan_from_blueprint(plan_raw, new_bp, source="blueprint edit", summary=body.note or f"Blueprint edited to v{version}.")
            db.save_blueprint(new_bp)
        hub.log(
            f"Blueprint v{version} saved after edit: {new_bp['block_count']} blocks. Plan approval was reset; material totals and steps were recalculated.",
            level="success", category="blueprint", project_id=project_id,
            data={"blueprint_id": new_bp["blueprint_id"], "version": version, "note": body.note[:200]},
        )
        return {"ok": True, "blueprint": new_bp, "plan": plan_data}

    @app.post(f"{API}/projects/{'{project_id}'}/blueprint/regenerate")
    def regenerate_blueprint_endpoint(project_id: str, body: BlueprintRegenerateRequest) -> dict[str, Any]:
        require_project(project_id)
        if _project_has_active_job(project_id):
            raise HTTPException(status_code=409, detail="Pause or stop the active job before regenerating the blueprint.", headers={"X-Error-Code": "job_active"})
        current = db.get_latest_blueprint(project_id)
        if not current:
            raise HTTPException(status_code=404, detail="Blueprint not found", headers={"X-Error-Code": "blueprint_missing"})
        plan_raw = db.get_project_plan(project_id)
        version = db.next_blueprint_version(project_id)
        try:
            new_bp = blueprint_contract.regenerate_blueprint(
                current, scope=body.scope, layer=body.layer, section=body.section,
                palette=body.palette, orientation=body.orientation,
                dimensions=body.dimensions.model_dump() if body.dimensions else None,
                roof_style=body.roof_style, version=version,
                source_plan_id=plan_raw["id"] if plan_raw else None,
            )
        except blueprint_contract.BlueprintValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})
        new_bp["project_id"] = project_id
        _persist_blueprint(project_id, new_bp)
        plan_data = None
        if plan_raw:
            plan_data = _apply_plan_from_blueprint(plan_raw, new_bp, source="blueprint regenerate", summary=body.note or f"Blueprint {body.scope} scope regenerated to v{version}.")
            db.save_blueprint(new_bp)
        hub.log(
            f"Blueprint v{version} regenerated ({body.scope}). Material totals and construction steps were rebuilt; approval reset.",
            level="success", category="blueprint", project_id=project_id,
            data={"blueprint_id": new_bp["blueprint_id"], "version": version, "scope": body.scope},
        )
        return {"ok": True, "blueprint": new_bp, "plan": plan_data}

    @app.post(f"{API}/projects/{'{project_id}'}/blueprint/approve")
    def approve_blueprint_endpoint(project_id: str, body: PlanApproveRequest) -> dict[str, Any]:
        plan_data, bp = _approve_plan_for_project(project_id, body.note)
        return {"ok": True, "blueprint": bp, "plan": plan_data}

    # ---------------------------------------------------- terrain survey (terrain-adaptive mode)
    @app.get(f"{API}/projects/{'{project_id}'}/terrain")
    def get_terrain(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        survey = _load_survey(project_id)
        observations = blueprint_contract.validate_observations(survey.get("observations") or []) if survey.get("observations") else []
        try:
            protected = blueprint_contract.validate_protected_areas(survey.get("protected_areas") or [])
        except blueprint_contract.BlueprintValidationError:
            protected = []
        return {"terrain": survey, "summary": blueprint_contract.survey_summary(observations, protected)}

    @app.put(f"{API}/projects/{'{project_id}'}/terrain")
    def update_terrain(project_id: str, body: TerrainUpdateRequest) -> dict[str, Any]:
        require_project(project_id)
        existing = _load_survey(project_id)
        merged = dict(existing)
        try:
            if body.observations is not None:
                merged["observations"] = blueprint_contract.validate_observations(body.observations)
            if body.protected_areas is not None:
                merged["protected_areas"] = blueprint_contract.validate_protected_areas(body.protected_areas)
            if body.location is not None:
                loc = body.location.model_dump(exclude_none=True)
                if loc.get("x") is None or loc.get("z") is None:
                    raise blueprint_contract.BlueprintValidationError("location needs at least x and z integers")
                for axis in ("x", "y", "z"):
                    v = loc.get(axis)
                    if v is not None and (isinstance(v, bool) or not isinstance(v, int)):
                        raise blueprint_contract.BlueprintValidationError(f"location.{axis} must be an integer")
                merged["location"] = loc
            if body.footprint_origin is not None:
                fo = body.footprint_origin
                if not isinstance(fo.get("x"), int) or isinstance(fo.get("x"), bool) or not isinstance(fo.get("z"), int) or isinstance(fo.get("z"), bool):
                    raise blueprint_contract.BlueprintValidationError("footprint_origin needs integer x and z")
                merged["footprint_origin"] = {"x": fo["x"], "z": fo["z"]}
            for key in ("max_cut", "max_fill", "floor_offset"):
                value = getattr(body, key)
                if value is not None:
                    merged[key] = value
            if body.strategy is not None:
                merged["strategy"] = body.strategy
        except blueprint_contract.BlueprintValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "terrain_invalid"})
        stored = db.save_terrain_survey(project_id, merged)
        summary = blueprint_contract.survey_summary(stored.get("observations") or [], stored.get("protected_areas") or [])
        hub.log(
            f"Terrain survey updated: {summary['cells']} cells ({summary['confirmed']} confirmed, {summary['estimated']} estimated, {summary['unknown']} unknown), {summary['protected_cells']} protected.",
            level="info", category="terrain", project_id=project_id, data=summary,
        )
        return {"ok": True, "terrain": stored, "summary": summary}

    @app.post(f"{API}/projects/{'{project_id}'}/terrain/capture-location")
    def capture_location(project_id: str, body: LocationCaptureRequest) -> dict[str, Any]:
        require_project(project_id)
        survey = _load_survey(project_id)
        if body.position:
            pos = body.position
            if any(isinstance(pos.get(axis), bool) or not isinstance(pos.get(axis), int) for axis in ("x", "y", "z")):
                raise HTTPException(status_code=400, detail="position must contain integer x, y and z", headers={"X-Error-Code": "terrain_invalid"})
            location = {
                "x": pos["x"], "y": pos["y"], "z": pos["z"],
                "world": body.world,
                "front": body.front,
                "verified": bool(body.verified),
                "source": "user-confirmed" if body.verified else "manual",
                "status": "confirmed" if body.verified else "estimated",
                "note": body.note,
                "captured": True,
            }
            survey["location"] = location
            stored = db.save_terrain_survey(project_id, survey)
            hub.log(
                f"Build location stored at X={location['x']}, Y={location['y']}, Z={location['z']} ({'user-confirmed' if body.verified else 'manual, unverified'}), front {body.front}.",
                level="success" if body.verified else "warn", category="terrain", project_id=project_id,
                data={"x": location["x"], "y": location["y"], "z": location["z"], "verified": location["verified"], "front": body.front},
            )
            return {"ok": True, "captured": True, "location": location, "terrain": stored, "message": "Location stored. Confirm the coordinates match Minecraft before generating a blueprint."}
        return {
            "ok": True,
            "captured": False,
            "location": survey.get("location"),
            "status": "unknown",
            "message": (
                "AiBuilder cannot read exact Minecraft coordinates from a screenshot. Stand at the build location, "
                "open the Minecraft coordinates (F3 or the Bedrock position display), then enter the position here to capture it."
            ),
        }

    @app.post(f"{API}/projects/{'{project_id}'}/terrain/evaluate")
    def evaluate_terrain_footprints(project_id: str, body: TerrainEvaluateRequest) -> dict[str, Any]:
        require_project(project_id)
        survey = _load_survey(project_id)
        if not survey.get("observations"):
            raise HTTPException(status_code=400, detail="Add terrain observations before evaluating footprints.", headers={"X-Error-Code": "terrain_survey_required"})
        try:
            observations = blueprint_contract.validate_observations(survey.get("observations") or [])
            protected = blueprint_contract.validate_protected_areas(survey.get("protected_areas") or [])
            result = blueprint_contract.evaluate_footprints(
                observations=observations, protected_areas=protected,
                requested_width=body.width, requested_depth=body.depth,
                orientation=body.orientation, center=body.center, max_slope=body.max_slope,
            )
        except blueprint_contract.BlueprintValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "terrain_invalid"})
        hub.log(
            f"Footprint evaluation: {len(result['candidates'])} candidate(s), feasible={result['feasible']}.",
            level="info", category="terrain", project_id=project_id,
            data={"requested": result["requested"], "feasible": result["feasible"]},
        )
        return {"ok": True, **result}

    # ---------------------------------------------------- controller, jobs, approvals, logs and chat
    @app.get(f"{API}/controller/status")
    def controller_status() -> dict[str, Any]:
        return engine.status()

    @app.post(f"{API}/controller/stop")
    def controller_stop() -> dict[str, Any]:
        return {"ok": True, "controller": engine.emergency_stop("Emergency stop requested by user")}

    @app.post(f"{API}/controller/reset-stop")
    def controller_reset_stop() -> dict[str, Any]:
        return engine.reset_stop()

    @app.get(f"{API}/controller/capture-windows")
    def capture_windows() -> dict[str, Any]:
        return {"ok": True, "windows": engine.list_capture_windows(), "selected": engine.capture_target()}

    @app.put(f"{API}/settings/capture-target")
    def update_capture_target(request: Request, body: CaptureTargetRequest) -> dict[str, Any]:
        auth.enforce_origin(request)
        try:
            target = engine.set_capture_target(body.window_id)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message, headers={"X-Error-Code": exc.code}) from exc
        return {"ok": True, "capture_target": target, "windows": engine.list_capture_windows()}

    @app.get(f"{API}/settings/auto-build")
    def get_auto_build() -> dict[str, Any]:
        return {"ok": True, "auto_build": engine.auto_build_config()}

    @app.put(f"{API}/settings/auto-build")
    def update_auto_build(request: Request, body: AutoBuildConfig) -> dict[str, Any]:
        auth.enforce_origin(request)
        cfg = engine.set_auto_build_config(body.model_dump())
        return {"ok": True, "auto_build": cfg}

    @app.post(f"{API}/controller/screenshot")
    def controller_screenshot(body: ScreenshotRequest | None = Body(default=None)) -> dict[str, Any]:
        body = body or ScreenshotRequest()
        if body.project_id:
            require_project(body.project_id)
        try:
            shot = engine.capture_now(body.project_id, window_id=body.window_id)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message, headers={"X-Error-Code": exc.code}) from exc
        return {"ok": True, "screenshot": _public_screenshot(shot), "capture_target": engine.capture_target()}

    @app.get(f"{API}/screenshots/{'{screenshot_id}'}/image")
    def screenshot_image(screenshot_id: str) -> FileResponse:
        shot = db.get_screenshot(screenshot_id)
        if not shot:
            raise HTTPException(status_code=404, detail="Screenshot not found")
        path = Path(str(shot.get("path") or ""))
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Screenshot image file is missing")
        return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    def _checklist_progress_payload(project_id: str) -> dict[str, Any]:
        bp = db.get_latest_blueprint(project_id)
        totals = {str(m["material_id"]): int(m["count"]) for m in (bp or {}).get("material_totals", [])}
        stored = db.get_checklist_progress(project_id)
        progress = {mid: min(max(0, int(stored.get(mid, 0))), required) for mid, required in totals.items() if int(stored.get(mid, 0)) > 0}
        total_required = sum(totals.values())
        total_gathered = sum(progress.values())
        return {
            "progress": progress,
            "total_required": total_required,
            "total_gathered": total_gathered,
            "percent": round(100 * total_gathered / total_required) if total_required else 0,
            "blueprint_id": (bp or {}).get("blueprint_id"),
            "blueprint_version": (bp or {}).get("version"),
        }

    @app.get(f"{API}/projects/{'{project_id}'}/checklist-progress")
    def get_checklist_progress(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        return {"ok": True, **_checklist_progress_payload(project_id)}

    @app.patch(f"{API}/projects/{'{project_id}'}/checklist-progress")
    def update_checklist_progress(project_id: str, body: ChecklistProgressUpdate) -> dict[str, Any]:
        require_project(project_id)
        bp = db.get_latest_blueprint(project_id)
        if not bp:
            raise HTTPException(status_code=409, detail="Generate a blueprint before tracking materials.", headers={"X-Error-Code": "blueprint_missing"})
        material_id = body.material_id.strip().replace("minecraft:", "")
        totals = {str(m["material_id"]): int(m["count"]) for m in bp.get("material_totals", [])}
        if material_id not in totals:
            raise HTTPException(status_code=400, detail=f"Material '{material_id}' is not in the current blueprint checklist.", headers={"X-Error-Code": "checklist_invalid"})
        required = totals[material_id]
        if body.gathered > required:
            raise HTTPException(status_code=400, detail=f"Gathered count {body.gathered} exceeds the required {required} for {material_id}.", headers={"X-Error-Code": "checklist_invalid"})
        db.set_checklist_progress(project_id, material_id, body.gathered)
        return {"ok": True, **_checklist_progress_payload(project_id)}

    @app.post(f"{API}/projects/{'{project_id}'}/checklist-progress/reset")
    def reset_checklist_progress(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        db.reset_checklist_progress(project_id)
        hub.log("Material checklist progress reset for this project.", level="info", category="materials", project_id=project_id)
        return {"ok": True, **_checklist_progress_payload(project_id)}

    @app.post(f"{API}/projects/{'{project_id}'}/materials/ready")
    def mark_materials_ready(project_id: str) -> dict[str, Any]:
        project = require_project(project_id)
        raw = db.get_project_plan(project_id)
        if not raw:
            raise HTTPException(status_code=409, detail="Generate a plan first")
        plan = planner.Plan.model_validate(raw)
        if project["mode"] != "survival" or plan.mode != "survival":
            raise HTTPException(status_code=409, detail="Materials readiness applies only to Survival mode", headers={"X-Error-Code": "wrong_mode"})
        missing = [m.name for m in plan.materials if m.role == "finish" and (m.remaining > 0 or m.status != "Ready")]
        if missing:
            raise HTTPException(status_code=409, detail="Materials are not ready: " + ", ".join(missing[:8]), headers={"X-Error-Code": "materials_not_ready"})
        plan.materials_ready = True
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        return {"ok": True, "detail": {"plan": data}}

    @app.post(f"{API}/projects/{'{project_id}'}/materials/refresh-inventory")
    def refresh_material_inventory(project_id: str) -> dict[str, Any]:
        project = require_project(project_id)
        if project["mode"] != "survival":
            raise HTTPException(status_code=409, detail="Inventory refresh is only available in Survival mode")
        observation = db.add_inventory_observation(project_id, "manual", {"note": "Inventory refresh requires user confirmation; no inventory was assumed."})
        return {"ok": True, "observation": observation}

    @app.post(f"{API}/projects/{'{project_id}'}/materials/generate-gathering-plan")
    def generate_gathering_plan(project_id: str) -> dict[str, Any]:
        project = require_project(project_id)
        raw = db.get_project_plan(project_id)
        if not raw:
            raise HTTPException(status_code=409, detail="Generate a plan first")
        plan = planner.Plan.model_validate(raw)
        if project["mode"] != "survival" or plan.mode != "survival":
            raise HTTPException(status_code=409, detail="Gathering plans are only available in Survival mode")
        planner.refresh_gathering_plan(plan)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        return {"ok": True, "plan": data, "gathering_plan": [m.model_dump(mode="json") for m in plan.materials if m.role == "finish" and m.remaining > 0]}

    @app.post(f"{API}/projects/{'{project_id}'}/materials/gather/start")
    def start_gathering(project_id: str) -> dict[str, Any]:
        project = require_project(project_id)
        raw = db.get_project_plan(project_id)
        if not raw:
            raise HTTPException(status_code=409, detail="Generate a plan first")
        plan = planner.Plan.model_validate(raw)
        if project["mode"] != "survival" or plan.mode != "survival":
            raise HTTPException(status_code=409, detail="Gathering is only available in Survival mode")
        approval = Approval(
            id=new_id("apr"), project_id=project_id, job_id=None, step_id=None, action_id=None,
            kind="gathering", status="pending", title="Approve Survival gathering",
            proposed_action="Gather only the listed materials from safe natural sources; do not mine or alter protected structures.",
            reason="Gathering can affect the world and requires explicit user attestation.",
            expected_outcome="Remaining finish materials are gathered safely.",
            location="User-confirmed safe natural sources", risk_level="medium",
            reversibility="partially reversible", scope="gathering checklist only",
            changes_design=False, attestation_required="I confirm these are safe natural sources and no protected structures will be altered.",
            created_at=now_iso(),
        ).model_dump(mode="json")
        db.save_approval(approval)
        return {"ok": True, "approval": approval}

    @app.post(f"{API}/projects/{'{project_id}'}/jobs")
    def start_project_job(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        try:
            job = engine.start_job(project_id)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc), headers={"X-Error-Code": exc.code})
        return {"ok": True, "job": job}

    @app.get(f"{API}/jobs/{'{job_id}'}")
    def get_job(job_id: str) -> dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        # Put operational state first for clients and useful failure diagnostics.
        ordered = ("id", "status", "pause_reason", "current_task", "errors", "verified_actions",
                   "project_id", "plan_id", "kind", "mode", "plan_version", "current_phase_id",
                   "current_step_id", "current_step_index", "repeat_index", "step_index",
                   "completed_step_ids", "started_at", "updated_at", "ended_at",
                   "last_verified_action", "last_verification", "manual_since_pause",
                   "recovered_from_checkpoint", "recovered_checkpoint_id", "total_actions_planned")
        public = {key: job[key] for key in ordered if key in job}
        return {"job": public}

    @app.post(f"{API}/jobs/{'{job_id}'}/pause")
    def pause_job(job_id: str) -> dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        engine.pause("Paused by user")
        return {"ok": True, "job": db.get_job(job_id), "controller": engine.status()}

    @app.post(f"{API}/jobs/{'{job_id}'}/resume")
    def resume_job(job_id: str, body: ResumeRequest) -> dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        try:
            result = engine.resume(confirm=body.confirm, note=body.note)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc), headers={"X-Error-Code": exc.code})
        return {"ok": True, "job": db.get_job(job_id), "controller": engine.status()}

    @app.post(f"{API}/jobs/{'{job_id}'}/recover")
    def recover_job(job_id: str, body: RecoverRequest) -> dict[str, Any]:
        try:
            job = engine.recover_job(job_id, confirm_world=body.confirm_world, note=body.note)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc), headers={"X-Error-Code": exc.code})
        return {"ok": True, "job": job, "controller": engine.status()}

    @app.get(f"{API}/jobs/{'{job_id}'}/recovery")
    def recovery_info(job_id: str) -> dict[str, Any]:
        try:
            return engine.recovery_info(job_id)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc), headers={"X-Error-Code": exc.code})

    @app.post(f"{API}/approvals/{'{approval_id}'}/approve")
    def approve_action(approval_id: str, body: ApprovalDecision) -> dict[str, Any]:
        stored = db.get_approval(approval_id)
        if stored and stored.get("kind") == "gathering" and stored.get("status") == "pending":
            if not body.attestation_confirmed:
                raise HTTPException(status_code=400, detail="This action requires you to confirm the attestation before it can run", headers={"X-Error-Code": "attestation_required"})
            stored["status"] = "approved"
            stored["decided_at"] = now_iso()
            stored["decision_note"] = redact(body.note)[:500]
            stored["attestation_confirmed"] = True
            db.save_approval(stored)
            return {"ok": True, "approval": stored}
        try:
            result = engine.decide_approval(approval_id, approved=True, attestation_confirmed=body.attestation_confirmed, note=body.note)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc), headers={"X-Error-Code": exc.code})
        return {"ok": True, **result}

    @app.post(f"{API}/approvals/{'{approval_id}'}/reject")
    def reject_action(approval_id: str, body: ApprovalDecision) -> dict[str, Any]:
        try:
            result = engine.decide_approval(approval_id, approved=False, attestation_confirmed=body.attestation_confirmed, note=body.note)
        except EngineError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc), headers={"X-Error-Code": exc.code})
        return {"ok": True, **result}

    @app.get(f"{API}/projects/{'{project_id}'}/checkpoints")
    def project_checkpoints(project_id: str, limit: int = 25) -> dict[str, Any]:
        require_project(project_id)
        return {"checkpoints": db.list_checkpoints(project_id=project_id, limit=max(1, min(limit, 200)))}

    @app.get(f"{API}/logs")
    def list_logs(project_id: str | None = None, limit: int = 200, level: str | None = None, category: str | None = None, after_id: int | None = None) -> dict[str, Any]:
        return {"logs": [json.loads(redact(dumps(row))) for row in db.list_logs(project_id=project_id, limit=max(1, min(limit, 1000)), level=level, category=category, after_id=after_id)]}

    @app.get(f"{API}/logs/export")
    def export_logs(project_id: str | None = None, format: str = "txt") -> Response:
        if format not in ("txt", "json"):
            raise HTTPException(status_code=400, detail="Export format must be txt or json")
        entries = [json.loads(redact(dumps(row))) for row in db.list_logs(project_id=project_id, limit=1000)]
        if format == "json":
            return JSONResponse({"app": "Minecraft Builder AI", "logs": entries}, headers={"Content-Disposition": "attachment; filename=logs.json"})
        content = "\n".join(f"[{x.get('ts','')}] [{x.get('level','info')}] {x.get('message','')}" for x in entries)
        return PlainTextResponse(content, headers={"Content-Disposition": "attachment; filename=logs.txt"})

    @app.post(f"{API}/projects/{'{project_id}'}/chat")
    def project_chat(project_id: str, body: ChatRequest) -> dict[str, Any]:
        require_project(project_id)
        try:
            return app.state.chat.handle(project_id, body.message, source=body.source, confidence=body.confidence)
        except (ValueError, EngineError, ProviderError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get(f"{API}/projects/{'{project_id}'}/chat")
    def get_project_chat(project_id: str, limit: int = 200) -> dict[str, Any]:
        require_project(project_id)
        return {"messages": db.list_chat(project_id, limit=max(1, min(limit, 500)))}

    @app.put(f"{API}/voice/state")
    def update_voice_state(request: Request, body: VoiceStateUpdate) -> dict[str, Any]:
        auth.enforce_origin(request)
        transient["voice_state"] = {"state": body.state, "detail": body.detail, "updated_at": now_iso()}
        hub.publish("voice", transient["voice_state"])
        return {"ok": True, **transient["voice_state"]}

    # ---------------------------------------------------- WebSocket
    @app.websocket(f"{API}/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if origin is not None and not auth.origin_allowed(origin):
            await ws.close(code=4403)
            return
        ctx = auth.authenticate(ws.cookies.get(SESSION_COOKIE))
        if ctx is None:
            await ws.close(code=4401)
            return
        await ws_manager.connect(ws)
        try:
            while True:
                payload = await ws.receive_json()
                if isinstance(payload, dict) and payload.get("type") == "ping":
                    await ws.send_json({"type": "pong", "data": {"ts": now_iso()}, "ts": now_iso()})
        except WebSocketDisconnect:
            pass
        finally:
            await ws_manager.disconnect(ws)

    # ---------------------------------------------------- HTTP exception handler
    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        code = (exc.headers or {}).get("X-Error-Code") if exc.headers else None
        return JSONResponse({"detail": exc.detail, "code": code or (exc.code if hasattr(exc, "code") else "unknown")}, status_code=exc.status_code)

    # Mount static files. The built index.html references root-absolute /assets and /favicon.svg paths.
    frontend_dist = config.frontend_dist
    dist_dir = frontend_dist if frontend_dist.exists() else Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if dist_dir.exists():
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")
        app.mount("/static", StaticFiles(directory=str(dist_dir)), name="static")
        favicon_file = dist_dir / "favicon.svg"
        if favicon_file.exists():
            @app.get("/favicon.svg", include_in_schema=False)
            def favicon_svg() -> FileResponse:
                return FileResponse(favicon_file, media_type="image/svg+xml")

    return app


app = create_app()