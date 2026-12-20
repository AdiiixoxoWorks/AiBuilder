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

from fastapi import FastAPI, File, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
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
    ChatRequest,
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
from .providers.base import ProviderError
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
    @app.get(f"{API}/bootstrap")
    def api_bootstrap(request: Request, project_id: str | None = None) -> dict[str, Any]:
        projects = db.list_projects()
        selected = db.get_project(project_id) if project_id else (projects[0] if projects else None)
        return {
            "version": __version__,
            "session": {"authenticated": True, "device_name": request.state.auth.device_name},
            "projects": projects,
            "project": selected,
            "plan": db.get_project_plan(selected["id"]) if selected else None,
            "settings": {
                "general": {**DEFAULT_GENERAL, **(db.get_setting("general_settings", {}) or {})},
                "provider": providers.public_settings(),
                "calibration": db.get_setting("controller_calibration", {}) or {},
                "controller": {"backend": gui_backend.name, "simulated": gui_backend.simulated, "game_app_names": list(config.game_app_names), "hotkey": engine.hotkey_status},
            },
            "controller": engine.status(),
            "logs": db.list_logs(project_id=selected["id"] if selected else None, limit=100),
            "jobs": db.list_jobs(project_id=selected["id"] if selected else None, limit=20),
        }

    # ---------------------------------------------------- projects
    @app.get(f"{API}/projects")
    def list_projects() -> dict[str, Any]:
        return {"projects": db.list_projects()}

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
        return {"project": project, "plan": db.get_project_plan(project_id), "images": db.list_project_images(project_id), "jobs": db.list_jobs(project_id, 20)}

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

    @app.post(f"{API}/projects/{'{project_id}'}/plan/generate")
    def generate_project_plan(project_id: str) -> dict[str, Any]:
        project = require_project(project_id)
        images = db.list_project_images(project_id)
        try:
            plan = planner.generate_plan(project, images, provider_registry=providers, log=hub.log)
        except (ValueError, ProviderError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        hub.log("Draft plan generated.", level="success", category="plan", project_id=project_id)
        return {"ok": True, "plan": data}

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
        raw = require_plan(project_id)
        try:
            plan = planner.patch_plan_fields(planner.Plan.model_validate(raw), body.model_dump(exclude_unset=True, exclude_none=True))
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        return {"ok": True, "plan": data}

    @app.post(f"{API}/projects/{'{project_id}'}/plan/revise")
    def revise_project_plan(project_id: str, body: PlanReviseRequest) -> dict[str, Any]:
        require_project(project_id)
        raw = require_plan(project_id)
        try:
            plan = planner.revise_plan(planner.Plan.model_validate(raw), body.instruction)
        except (ValueError, ProviderError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        return {"ok": True, "plan": data}

    @app.post(f"{API}/projects/{'{project_id}'}/plan/approve")
    def approve_project_plan(project_id: str, body: PlanApproveRequest) -> dict[str, Any]:
        require_project(project_id)
        raw = db.get_project_plan(project_id)
        if not raw:
            raise HTTPException(status_code=409, detail="Generate a plan before approving")
        plan = planner.approve_plan(planner.Plan.model_validate(raw), approved_by=request_device_name(), note=body.note)
        data = plan.model_dump(mode="json")
        db.save_plan(data)
        hub.log("Plan approved by the local user.", level="success", category="approval", project_id=project_id)
        return {"ok": True, "plan": data}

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
            plan = planner.apply_material_substitute(plan, requirement_id, patch["substitute_material_id"], patch.get("substitute_name", patch["substitute_material_id"]))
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
    @app.get(f"{API}/projects/{'{project_id}'}/blueprint")
    def get_blueprint(project_id: str) -> dict[str, Any]:
        require_project(project_id)
        saved = db.get_setting("blueprint:" + project_id)
        if not saved:
            raise HTTPException(status_code=404, detail="Blueprint not found")
        return {"blueprint": saved}

    @app.put(f"{API}/projects/{'{project_id}'}/blueprint")
    def save_blueprint(project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_project(project_id)
        try:
            dimensions = body.get("dimensions")
            blocks = body.get("blocks")
            corner_a = body.get("corner_a")
            corner_b = body.get("corner_b")
            orientation = str(body.get("front", body.get("orientation", "south"))).lower()
            origin = body.get("origin")
            bounds = body.get("bounds")
            if corner_a is not None or corner_b is not None:
                if not isinstance(corner_a, dict) or not isinstance(corner_b, dict):
                    raise blueprint_contract.BlueprintValidationError("corner_a and corner_b must both be coordinate objects")
                axes = ("x", "y", "z")
                if any(isinstance(c.get(axis), bool) or not isinstance(c.get(axis), int) for c in (corner_a, corner_b) for axis in axes):
                    raise blueprint_contract.BlueprintValidationError("corner coordinates must be integers")
                min_x, max_x = sorted((corner_a["x"], corner_b["x"]))
                min_y, max_y = sorted((corner_a["y"], corner_b["y"]))
                min_z, max_z = sorted((corner_a["z"], corner_b["z"]))
                height = dimensions.get("height") if isinstance(dimensions, dict) else body.get("height")
                if height is None:
                    height = max_y - min_y + 1
                width_span, depth_span = max_x - min_x + 1, max_z - min_z + 1
                dimensions = {
                    "width": depth_span if orientation in ("east", "west") else width_span,
                    "depth": width_span if orientation in ("east", "west") else depth_span,
                    "height": height,
                }
                origin = {"x": min_x, "y": min_y, "z": min_z}
                bounds = {
                    "x": {"min": min_x, "max": max_x},
                    "y": {"min": min_y, "max": min_y + height - 1},
                    "z": {"min": min_z, "max": max_z},
                }
            validated = blueprint_contract.validate_blueprint(
                dimensions=dimensions,
                blocks=blocks,
                origin=origin,
                orientation=orientation,
            )
            if bounds:
                world_blocks = []
                for block in validated["blocks"]:
                    world = blueprint_contract.transform_block_to_world(
                        block, origin=validated["origin"], dimensions=validated["dimensions"],
                        orientation=validated["orientation"], bounds=bounds,
                    )
                    world_blocks.append({**block, "world": world})
                validated["world_blocks"] = world_blocks
                validated["bounds"] = bounds
            validated["front"] = orientation
            validated["status"] = "validated"
        except (blueprint_contract.BlueprintValidationError, TypeError, AttributeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc), headers={"X-Error-Code": "blueprint_invalid"})
        db.set_setting("blueprint:" + project_id, validated)
        hub.log("Voxel blueprint validated and saved.", level="success", category="blueprint", project_id=project_id, data={"block_count": validated["block_count"], "orientation": orientation})
        return {"ok": True, "blueprint": validated}

    @app.post(f"{API}/projects/{'{project_id}'}/blueprint/validate")
    def validate_blueprint(project_id: str, body: dict[str, Any]) -> dict[str, Any]:
        return save_blueprint(project_id, body)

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

    # Mount static files
    frontend_dist = config.frontend_dist
    if frontend_dist.exists():
        app.mount("/static", StaticFiles(directory=str(frontend_dist)), name="static")
    else:
        fallback = Path(__file__).resolve().parents[2] / "frontend" / "dist"
        if fallback.exists():
            app.mount("/static", StaticFiles(directory=str(fallback)), name="static")

    return app


app = create_app()