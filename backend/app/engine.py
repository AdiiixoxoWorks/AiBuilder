"""Job engine: observe → validate → approve → act → release → verify → checkpoint.

This is the only component that calls the InputController. AI output reaches it only as
validated ActionProposal objects stored in an approved plan.
"""
from __future__ import annotations

import math
import re
import threading
import time
import traceback
from typing import Any, Callable

from PIL import Image

from .automation.base import (
    AutomationError,
    AutomationPaused,
    BoundsError,
    EmergencyStopTriggered,
    FailSafeTriggered,
    FocusLostError,
    PermissionMissingError,
    ScreenCaptureError,
)
from .automation.controller import InputController
from .imaging import changed_fraction, coarsened_signature, difference_score, save_jpeg, sha256_bytes, signature_diff
_LEGACY_BATCH_TARGET = re.compile(
    r"^Blueprint v\d+ layer y=-?\d+ \S+: place (\d+) × (.+?) at world targets: (.+)$", re.S
)
_LEGACY_SINGLE_TARGET = re.compile(
    r"^World X=\s*(-?\d+), Y=\s*(-?\d+), Z=\s*(-?\d+) — place (.+?) \(.+?, layer y=-?\d+, blueprint v\d+\)$", re.S
)


def readable_target_hint(text: str | None) -> str:
    """Show placement targets as short Minecraft-style X, Y, Z lines."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    single = _LEGACY_SINGLE_TARGET.match(raw)
    if single:
        return f"Place {single.group(4)} at X: {single.group(1)}, Y: {single.group(2)}, Z: {single.group(3)}"
    batch = _LEGACY_BATCH_TARGET.match(raw)
    if batch:
        coords = []
        for item in batch.group(3).split(";"):
            item = item.strip()
            if item:
                coords.append(re.sub(r"\b([XYZ])=\s*(-?\d+)", r"\1: \2", item))
        if coords:
            return f"Place {batch.group(1)} × {batch.group(2)} at:\n" + "\n".join(coords)
    return re.sub(r"\b([XYZ])=\s*(-?\d+)", r"\1: \2", raw)


from . import autobuild
from .models import (
    ActionProposal,
    Approval,
    Checkpoint,
    Job,
    Mode,
    Plan,
    PlanStep,
)
from .providers.base import ProviderError
from .safety import ValidationResult, action_to_primitives, validate_action
from .util import dumps, new_id, now_iso, redact

FOCUS_WAIT_SECONDS = 20.0
MANUAL_FOCUS_WAIT_SECONDS = 15.0
MAX_VERIFICATION_RETRIES = 2  # total attempts = 1 + retries
DEFAULT_GENERAL = {
    "personality": "friendly_builder",
    "conversation_mode": "building_companion",
    "suggestion_interval_seconds": 300,
    "screenshot_interval_seconds": 1.0,
    "browser_disconnect_grace_seconds": None,
    "screenshot_retention": None,
    "external_images_consent": False,
    "voice_tts_enabled": True,
    "voice_muted": False,
    "voice_auto_speak": True,
    "voice_rate": 1.0,
    "voice_pitch": 1.0,
    "voice_volume": 1.0,
    "voice_name": "",
    "speech_lang": "en-US",
    "spoken_length": "normal",
    "continuous_listening": False,
    "controller_backend": None,
    "selected_game_app": None,
}
MOVE_KEYS = {"forward": "w", "back": "s", "left": "a", "right": "d", "ascend": "space", "descend": "shift"}
DEFAULT_AUTO_BUILD = {
    "enabled": False,
    "x": 0.0,
    "y": 0.0,
    "z": 0.0,
    "yaw": 0.0,
    "pitch": 0.0,
    "degrees_per_pixel": 0.15,
}


class EngineError(Exception):
    def __init__(self, message: str, *, status: int = 409, code: str = "engine_error", data: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.data = data or {}


class ConfirmationRequired(EngineError):
    def __init__(self, message: str, data: dict[str, Any] | None = None):
        super().__init__(message, status=409, code="confirmation_required", data=data)


class ApprovalRejected(Exception):
    pass


class HelpPause(Exception):
    """A safety condition asks the worker to pause for human help."""


class Engine:
    def __init__(
        self,
        db,
        hub,
        controller: InputController,
        config,
        providers=None,
        *,
        ws_clients_provider: Callable[[], int] | None = None,
        suggestion_hook: Callable[[str, str], None] | None = None,
        hotkey_status: dict[str, Any] | None = None,
    ):
        self.db = db
        self.hub = hub
        self.controller = controller
        self.backend = controller.backend
        self.config = config
        self.providers = providers
        self._ws_clients = ws_clients_provider or (lambda: 1)
        self.suggestion_hook = suggestion_hook
        self.hotkey_status = hotkey_status or {"available": False, "label": "not started", "error": ""}

        self._lock = threading.RLock()
        self._state_lock = threading.RLock()  # serializes state mutations that touch controller & DB
        self.state = "idle"  # idle | running | waiting_approval | paused | stopped | completed
        self.owner = "user"  # user | ai
        self.job_id: str | None = None
        self.project_id: str | None = None
        self.plan_id: str | None = None
        self.pause_reason = ""
        self.stop_reason = ""
        self.pending_approval_id: str | None = None
        self._approval_result: dict[str, Any] | None = None
        self._pause_event = threading.Event()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._worker_alive = False
        self._selftest_passed = False
        self._attempts: dict[str, int] = {}
        self._last_post_sig: list[float] | None = None
        self._pause_sig: list[float] | None = None
        self._last_screenshot_id: str | None = None
        self._last_screenshot_at: str | None = None
        self._browser_absent_since: float | None = None
        self._manual_thread: threading.Thread | None = None
        self._manual_stop_event = threading.Event()
        self._last_proposed: dict[str, Any] | None = None
        self._last_verification: dict[str, Any] | None = None
        self._last_verified_action: str = ""
        self._manual_focus_waiting = False

        controller.set_guard(self._input_guard)
        self._prepare_startup_recovery()

    # ------------------------------------------------------------------ util
    def _general(self) -> dict[str, Any]:
        stored = self.db.get_setting("general_settings", {}) or {}
        return {**DEFAULT_GENERAL, **stored}

    def _calibration(self) -> dict[str, float]:
        raw = self.db.get_setting("controller_calibration", {}) or {}
        out: dict[str, float] = {}
        for name in ("creative_search", "creative_first_result"):
            if isinstance(raw.get(name), dict) and "x" in raw[name] and "y" in raw[name]:
                out[name] = {"x": float(raw[name]["x"]), "y": float(raw[name]["y"])}  # type: ignore[assignment]
        return out

    def calibration_public(self) -> dict[str, Any]:
        raw = self.db.get_setting("controller_calibration", {}) or {}
        out = {}
        for name in ("creative_search", "creative_first_result"):
            if isinstance(raw.get(name), dict) and "x" in raw[name] and "y" in raw[name]:
                out[name] = {"x": float(raw[name]["x"]), "y": float(raw[name]["y"])}
            else:
                out[name] = None
        return out

    def auto_build_config(self) -> dict[str, Any]:
        stored = self.db.get_setting("auto_build", {}) or {}
        out = dict(DEFAULT_AUTO_BUILD)
        try:
            out["enabled"] = bool(stored.get("enabled", False))
        except Exception:
            out["enabled"] = False
        for key in ("x", "y", "z", "yaw", "pitch", "degrees_per_pixel"):
            try:
                out[key] = float(stored.get(key, DEFAULT_AUTO_BUILD[key]))
            except (TypeError, ValueError):
                out[key] = DEFAULT_AUTO_BUILD[key]
        out["degrees_per_pixel"] = max(0.01, min(5.0, out["degrees_per_pixel"]))
        return out

    def set_auto_build_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        merged = dict(DEFAULT_AUTO_BUILD)
        merged.update({k: cfg[k] for k in DEFAULT_AUTO_BUILD if k in cfg})
        merged["enabled"] = bool(merged.get("enabled"))
        for key in ("x", "y", "z", "yaw", "pitch", "degrees_per_pixel"):
            merged[key] = float(merged[key])
        merged["degrees_per_pixel"] = max(0.01, min(5.0, merged["degrees_per_pixel"]))
        self.db.set_setting("auto_build", merged)
        self._publish()
        return merged

    def _log(self, message: str, *, level: str = "info", category: str = "system", project_id: str | None = None, job_id: str | None = None, data: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.hub.log(message, level=level, category=category, project_id=project_id, job_id=job_id, data=data)

    def _require_project(self, project_id: str) -> dict[str, Any]:
        project = self.db.get_project(project_id)
        if not project:
            raise EngineError("Project not found", status=404, code="not_found")
        return project

    def _executable_steps(self, plan: Plan | dict[str, Any]) -> list[PlanStep]:
        if isinstance(plan, dict):
            plan = Plan.model_validate(plan)
        return [s for s in plan.steps if s.action is not None]

    def _phase_for_step(self, plan: Plan, step: PlanStep | None) -> dict[str, Any] | None:
        if step is None:
            return None
        for p in sorted(plan.phases, key=lambda p: p.order):
            if p.id == step.phase_id:
                return p.model_dump()
        return None

    # -------------------------------------------------------------- startup
    def _prepare_startup_recovery(self) -> None:
        """Never auto-resume. Mark jobs left active by a previous process as interrupted."""
        for job in self.db.list_jobs(limit=200):
            if job["status"] in ("running", "waiting_approval", "paused"):
                job["status"] = "interrupted"
                job["pause_reason"] = "Controller restarted. Verify the world, then recover from the last checkpoint."
                job["updated_at"] = now_iso()
                self.db.save_job(job)
                for ap in self.db.list_approvals(project_id=job["project_id"], status="pending"):
                    if ap.get("job_id") == job["id"]:
                        ap["status"] = "expired"
                        ap["decided_at"] = now_iso()
                        ap["decision_note"] = "Controller restarted."
                        self.db.save_approval(ap)

    # --------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        with self._lock:
            job = self.db.get_job(self.job_id) if self.job_id else None
            raw_plan = self.db.get_plan(self.plan_id) if self.plan_id else None
            plan = Plan.model_validate(raw_plan) if raw_plan else None
            steps = self._executable_steps(plan) if plan else []
            step = steps[job["step_index"]] if job and 0 <= job.get("step_index", 0) < len(steps) else None
            phase = self._phase_for_step(plan, step) if plan and step else None
            pending = self.db.get_approval(self.pending_approval_id) if self.pending_approval_id else None
            if pending and pending["status"] != "pending":
                pending = None
            data: dict[str, Any] = {
                "state": self.state,
                "owner": self.owner,
                "job_id": self.job_id,
                "project_id": self.project_id,
                "plan_id": self.plan_id,
                "job_status": job["status"] if job else None,
                "job_kind": job.get("kind") if job else None,
                "pause_reason": self.pause_reason,
                "stop_reason": self.stop_reason,
                "pending_approval": pending,
                "step_index": job.get("step_index", 0) if job else 0,
                "step_count": len(steps),
                "repeat_index": job.get("repeat_index", 0) if job else 0,
                "repeat_total": step.repeat if step else 0,
                "step_id": step.id if step else None,
                "step_title": step.title if step else None,
                "phase_id": phase["id"] if phase else None,
                "phase_title": phase["title"] if phase else None,
                "current_task": job.get("current_task", "") if job else "",
                "verified_actions": job.get("verified_actions", 0) if job else 0,
                "total_actions_planned": job.get("total_actions_planned", 0) if job else 0,
                "last_verified_action": job.get("last_verified_action", "") if job else self._last_verified_action,
                "last_verification": job.get("last_verification") if job else self._last_verification,
                "worker_alive": self._worker_alive,
                "selftest_passed": self._selftest_passed,
                "manual_active": bool(self._manual_thread and self._manual_thread.is_alive()),
                "manual_focus_waiting": self._manual_focus_waiting,
                "ws_clients": self._ws_clients(),
                "hotkey": self.hotkey_status,
                "backend": self.backend.describe(),
                "calibration": self.calibration_public(),
                "capture_target": self.capture_target(),
                "auto_build": self.auto_build_config(),
                "last_screenshot_id": self._last_screenshot_id,
                "last_screenshot_at": self._last_screenshot_at,
            }
        # Cocoa/capture permission queries happen outside the engine lock.
        perms = self.controller.permissions()
        focus = self.controller.current_focus()
        data["permissions"] = perms
        data["foreground_app"] = focus
        data["game_focused"] = bool(focus.get("is_game"))
        data["held_inputs"] = self.controller.held_snapshot()
        return data

    def _publish(self) -> None:
        self.hub.publish("controller", self.status())

    def set_ws_clients_provider(self, provider: Callable[[], int]) -> None:
        self._ws_clients = provider

    def set_hotkey_status(self, info: dict[str, Any]) -> None:
        self.hotkey_status = info
        self._publish()

    # ------------------------------------------------------------ guard/holds
    def _input_guard(self) -> None:
        with self._lock:
            if self._stop_event.is_set() or self.state == "stopped":
                raise EmergencyStopTriggered("Emergency stop is active")
            if self._pause_event.is_set() or self.state != "running" or self.owner != "ai":
                raise AutomationPaused("Automation is not running")

    def _manual_guard(self) -> None:
        with self._lock:
            if self._stop_event.is_set() and self.state == "stopped":
                raise EmergencyStopTriggered("Emergency stop is latched; reset it before sending input")
            if self._manual_stop_event.is_set():
                raise AutomationPaused("Manual movement stopped")

    def _manual_hold_guard(self) -> None:
        self._manual_guard()
        with self._lock:
            if self.state == "stopped":
                raise EmergencyStopTriggered("Emergency stop is latched")

    def _browser_disconnected_too_long(self) -> bool:
        grace = self._general().get("browser_disconnect_grace_seconds")
        if grace is None:
            grace = self.config.ws_grace_seconds
        grace = max(2.0, float(grace))
        try:
            count = int(self._ws_clients())
        except Exception:
            count = 0
        if count > 0:
            self._browser_absent_since = None
            return False
        now = time.monotonic()
        if self._browser_absent_since is None:
            self._browser_absent_since = now
        return (now - self._browser_absent_since) > grace

    def _check_interrupt(self) -> None:
        with self._lock:
            if self._stop_event.is_set() or self.state == "stopped":
                raise EmergencyStopTriggered("Emergency stop is active")
            if self._pause_event.is_set() or self.state == "paused":
                raise AutomationPaused("Paused")
        if self._browser_disconnected_too_long():
            raise AutomationPaused("Browser live connection was absent. Automation paused safely; reconnect and resume.")

    def _wait_for_game_focus(self, timeout: float = FOCUS_WAIT_SECONDS, purpose: str = "") -> None:
        logged = False
        start = time.monotonic()
        while True:
            self._check_interrupt()
            focus = self.controller.current_focus()
            if focus.get("is_game"):
                return
            if not logged:
                logged = True
                self._log(
                    f"Waiting up to {int(timeout)}s for Minecraft to be the foreground app ({purpose or 'next action'}). "
                    "Switch to Minecraft now. No input is sent to other apps.",
                    level="info",
                    category="input",
                    project_id=self.project_id,
                    job_id=self.job_id,
                )
                self._publish()
            if time.monotonic() - start > timeout:
                raise FocusLostError(
                    f"Minecraft did not come to the foreground within {int(timeout)} seconds. "
                    "Switch to Minecraft and press Resume. No input was sent."
                )
            time.sleep(0.1)

    # ------------------------------------------------------------- screenshot
    def capture_target(self) -> dict[str, Any] | None:
        raw = self.db.get_setting("capture_target", None)
        if isinstance(raw, dict) and raw.get("window_id"):
            return raw
        return None

    def list_capture_windows(self) -> list[dict[str, Any]]:
        if not hasattr(self.backend, "list_capture_windows"):
            return []
        try:
            return list(self.backend.list_capture_windows(getattr(self.config, "game_app_names", ("Minecraft", "Blockintosh", "wine"))))
        except Exception:
            return []

    def set_capture_target(self, window_id: int | None) -> dict[str, Any] | None:
        if window_id is None:
            self.db.set_setting("capture_target", None)
            return None
        match = next((w for w in self.list_capture_windows() if int(w.get("window_id", 0)) == int(window_id)), None)
        if match is None:
            raise EngineError(
                "That window is no longer open. Pick a window again before capture.",
                status=404,
                code="capture_window_missing",
            )
        target = {
            "window_id": int(match["window_id"]),
            "app": str(match.get("app") or ""),
            "title": str(match.get("title") or ""),
        }
        self.db.set_setting("capture_target", target)
        return target

    def _capture(self, project_id: str | None, job_id: str | None, label: str, *, log: bool = True, window_id: int | None = None) -> tuple[dict[str, Any], Image.Image]:
        target_window = window_id
        if target_window is None and hasattr(self.backend, "capture_window"):
            saved = self.capture_target()
            if saved:
                target_window = int(saved["window_id"])
        try:
            if target_window is not None and hasattr(self.backend, "capture_window"):
                img = self.backend.capture_window(int(target_window))
            else:
                img = self.backend.capture()
        except (PermissionMissingError, ScreenCaptureError) as exc:
            raise
        except Exception as exc:
            raise ScreenCaptureError(f"Could not capture the screen: {type(exc).__name__}: {str(exc)[:160]}") from exc
        sid = new_id("shot")
        folder = self.config.screenshots_dir / (project_id or "global")
        path = folder / f"{sid}.jpg"
        save_jpeg(img, path)
        meta = {
            "id": sid,
            "project_id": project_id,
            "job_id": job_id,
            "path": str(path),
            "width": img.width,
            "height": img.height,
            "captured_at": now_iso(),
            "backend": self.backend.name,
            "simulated": self.backend.simulated,
            "label": label,
            "sha256": None,
            "meta": {"label": label},
        }
        self.db.add_screenshot(meta)
        retention = self._general().get("screenshot_retention") or self.config.screenshot_retention
        stale = self.db.prune_screenshots(project_id, int(retention))
        for old in stale:
            try:
                from pathlib import Path

                Path(old).unlink(missing_ok=True)
            except OSError:
                pass
        public = {k: v for k, v in meta.items() if k != "path"}
        with self._lock:
            self._last_screenshot_id = sid
            self._last_screenshot_at = meta["captured_at"]
        self.hub.publish("screenshot", public)
        if log:
            self._log(
                f"Screenshot captured ({label})" + (" — simulated backend" if self.backend.simulated else ""),
                level="info",
                category="screenshot",
                project_id=project_id,
                job_id=job_id,
                data={"screenshot_id": sid, "backend": self.backend.name, "simulated": self.backend.simulated, "label": label},
            )
        return public, img

    def capture_after_focus(self, project_id: str | None, purpose: str = "capture", timeout: float = FOCUS_WAIT_SECONDS) -> tuple[dict[str, Any], Image.Image]:
        """Wait (browser fetch keeps running) for Minecraft focus, then capture. Sends no input."""
        with self._lock:
            if self.state == "stopped":
                raise EngineError("Emergency stop is latched. Reset the stop before capturing a fresh game view.", status=409, code="estop_latched")
            if self.state in ("running", "waiting_approval"):
                raise EngineError("A job is active and captures its own screenshots.", status=409, code="busy")
        start = time.monotonic()
        logged = False
        while True:
            with self._lock:
                if self.state == "stopped":
                    raise EngineError("Emergency stop was pressed while waiting for Minecraft focus.", status=409, code="estop_latched")
            focus = self.controller.current_focus()
            if focus.get("is_game"):
                break
            if time.monotonic() - start > timeout:
                raise EngineError(
                    f"Minecraft did not come to the foreground within {int(timeout)} seconds, so no fresh {purpose} screenshot was captured. "
                    "Click again and switch to Minecraft (Cmd+Tab) within the countdown.",
                    status=408,
                    code="focus_timeout",
                )
            if not logged:
                logged = True
                self._log(
                    f"Waiting up to {int(timeout)}s for Minecraft focus to capture a fresh {purpose} screenshot. Switch to Minecraft now; no input is sent.",
                    level="info",
                    category="screenshot",
                    project_id=project_id,
                )
                self.hub.publish("focus_wait", {"project_id": project_id, "purpose": purpose, "seconds": int(timeout), "message": f"Switch to Minecraft within {int(timeout)}s to capture {purpose}."})
                self._publish()
            time.sleep(0.15)
        try:
            return self._capture(project_id, self.job_id, purpose, log=True)
        except PermissionMissingError as exc:
            raise EngineError(str(exc), status=409, code="permission_required") from exc
        except ScreenCaptureError as exc:
            raise EngineError(str(exc), status=409, code="screenshot_failed") from exc

    def recovery_preview(self, job_id: str) -> dict[str, Any]:
        """Wait for game focus, capture a fresh screenshot, and compare it with the checkpoint."""
        job = self.db.get_job(job_id)
        if not job:
            raise EngineError("Job not found", status=404, code="not_found")
        if job["status"] not in ("interrupted", "paused"):
            raise EngineError("This job is not waiting for checkpoint recovery.", status=409, code="not_recoverable")
        with self._lock:
            if self.state in ("running", "waiting_approval"):
                raise EngineError("A job is active. Stop it before reviewing a recovery.", status=409, code="job_active")
        if not self.backend.simulated:
            start = time.monotonic()
            logged = False
            while True:
                if self.controller.current_focus().get("is_game"):
                    break
                if time.monotonic() - start > FOCUS_WAIT_SECONDS:
                    raise EngineError(
                        f"Minecraft did not come to the foreground within {int(FOCUS_WAIT_SECONDS)} seconds, so no fresh recovery screenshot was captured. "
                        "Try again and switch to Minecraft within the countdown.",
                        status=408,
                        code="focus_timeout",
                    )
                if not logged:
                    logged = True
                    self._log(
                        f"Waiting up to {int(FOCUS_WAIT_SECONDS)}s for Minecraft focus to capture the fresh recovery screenshot. Switch to Minecraft now; no input is sent.",
                        level="info",
                        category="checkpoint",
                        project_id=job["project_id"],
                        job_id=job_id,
                    )
                    self.hub.publish("focus_wait", {"project_id": job["project_id"], "purpose": "recovery", "seconds": int(FOCUS_WAIT_SECONDS), "message": f"Switch to Minecraft within {int(FOCUS_WAIT_SECONDS)}s to capture the fresh recovery screenshot."})
                time.sleep(0.15)
        return self.recovery_info(job_id)

    def capture_now(self, project_id: str | None = None, *, window_id: int | None = None, purpose: str = "capture") -> dict[str, Any]:
        """Capture the selected window directly, or wait for game focus when no window is selected."""
        with self._lock:
            if self.state == "stopped":
                raise EngineError("Emergency stop is latched. Reset the stop before capturing a fresh view.", status=409, code="estop_latched")
            if self.state in ("running", "waiting_approval"):
                raise EngineError("A job is active and captures its own screenshots.", status=409, code="busy")
        if project_id:
            self._require_project(project_id)
        if window_id is not None:
            self.set_capture_target(window_id)
        target = self.capture_target()
        try:
            if target is not None and hasattr(self.backend, "capture_window"):
                meta, _img = self._capture(project_id, self.job_id, purpose, log=True, window_id=int(target["window_id"]))
            else:
                meta, _img = self.capture_after_focus(project_id, purpose)
        except PermissionMissingError as exc:
            raise EngineError(str(exc), status=409, code="permission_required") from exc
        except ScreenCaptureError as exc:
            message = str(exc)
            if target is not None:
                message += " Pick the window again in the calibration overlay."
            raise EngineError(message, status=409, code="screenshot_failed") from exc
        self._publish()
        return meta

    def refresh_screenshot(self, project_id: str | None = None, *, log: bool = True) -> dict[str, Any]:
        if self.state in ("running", "waiting_approval"):
            raise EngineError("Refresh is handled automatically while a job is active.", status=409, code="busy")
        if project_id:
            self._require_project(project_id)
        try:
            meta, _img = self._capture(project_id, self.job_id, "manual-refresh", log=log)
        except PermissionMissingError as exc:
            self._log(str(exc), level="error", category="error", project_id=project_id)
            raise EngineError(str(exc), status=409, code="permission_required") from exc
        except ScreenCaptureError as exc:
            self._log(str(exc), level="error", category="error", project_id=project_id)
            raise EngineError(str(exc), status=409, code="screenshot_failed") from exc
        self._publish()
        return meta

    # --------------------------------------------------------------- approvals
    def _approval_model(self, **kwargs: Any) -> Approval:
        return Approval(id=new_id("apr"), created_at=now_iso(), **kwargs)

    def _worksite_approval(self, job: dict[str, Any], plan: Plan) -> Approval:
        palette = ", ".join(f"{e.survival_slot if plan.mode == 'survival' else e.creative_slot}: {e.material}" for e in plan.palette)
        survival_note = (
            " Hotbar setup for Survival: " + palette + ". Confirm the slots hold these blocks and all materials are ready."
            if plan.mode == "survival"
            else ""
        )
        return self._approval_model(
            project_id=plan.project_id,
            job_id=job["id"],
            kind="worksite",
            title="Confirm worksite & begin",
            proposed_action=f"Capture the baseline and start the approved plan '{plan.title}' at your current position.",
            reason="Phase 1 always confirms the intended world and worksite before any automated input.",
            expected_outcome="The baseline screenshot is stored, the emergency-release self-test runs, and phase steps begin with further approvals where required.",
            location="Player's current position and crosshair; approved footprint is centered at the worksite you marked.",
            risk_level="medium",
            reversibility="No blocks change in this approval; construction actions follow the approved plan.",
            scope="This job at this worksite only.",
            changes_design=False,
            attestation_required=(
                "I confirm Minecraft is at the intended worksite; the build area is clear; protected structures will not be touched; "
                "I will switch back to Minecraft after approving; and unknown state is not assumed." + survival_note
            ),
        )

    def _action_approval(self, job: dict[str, Any], plan: Plan, step: PlanStep, validation: ValidationResult, repeat_index: int, repeat_total: int) -> Approval:
        action = validation.action
        assert action is not None
        t = action.action_type
        p = action.parameters
        raw_target = step.target_hint or action.target_hint or ""
        display_target = readable_target_hint(raw_target)
        if t == "place_at_crosshair":
            item = str(p.get("expected_item", "block")).replace("minecraft:", "").replace("_", " ")
            title = f"Aim & place: {item}"
            proposed = display_target or action.description or f"Place one {item} at the crosshair."
        elif t == "remove_at_crosshair":
            title = "Remove block at crosshair"
            proposed = action.description or "Remove the block under the crosshair (normal left-click hold)."
        elif t == "mine_at_crosshair":
            title = "Mine block at crosshair (Survival)"
            proposed = action.description or "Mine the block under the crosshair with a bounded left-click hold."
        else:
            title = action.description or step.title
            proposed = action.description or step.title
        kind = validation.approval_kind if validation.approval_kind in ("aim", "action") else "action"
        scope = f"Step '{step.title}' — iteration {repeat_index + 1} of {repeat_total}. " + action.scope
        attestation = validation.attestation_required
        if attestation and raw_target and display_target and display_target != raw_target:
            attestation = attestation.replace(raw_target, display_target)
        batch_repeat = t == "place_at_crosshair" and validation.approval_kind == "aim" and repeat_total > 1
        if batch_repeat:
            remaining = repeat_total - repeat_index - 1
            scope = (
                f"Step '{step.title}' — all {repeat_total - repeat_index} remaining placements. "
                f"This approval covers the remaining {remaining} placement(s) in this step unless a verification check fails. "
                + action.scope
            )
            if attestation:
                attestation = attestation + f" This approval also covers the remaining {remaining} placement(s) in this step until a check fails."
        return self._approval_model(
            project_id=plan.project_id,
            job_id=job["id"],
            step_id=step.id,
            action_id=action.action_id,
            kind=kind,  # type: ignore[arg-type]
            title=title,
            proposed_action=proposed,
            reason=validation.approval_reason,
            expected_outcome=action.expected_result or action.expected_outcome or step.description,
            location=action.location_hint or (display_target or "Crosshair target, visible game window"),
            risk_level=validation.risk_level,  # type: ignore[arg-type]
            reversibility=action.reversibility,
            scope=scope,
            changes_design=action.changes_design,
            attestation_required=attestation,
        )

    def _view_change_approval(self, job: dict[str, Any], plan: Plan, detail: str) -> Approval:
        return self._approval_model(
            project_id=plan.project_id,
            job_id=job["id"],
            kind="view_change",
            title="View changed — confirm before continuing",
            proposed_action="Continue the approved step from the current view.",
            reason=detail,
            expected_outcome="The next action runs only if you confirm the current view is the intended worksite and is safe.",
            location="Current Minecraft view",
            risk_level="medium",
            reversibility="No input has been sent for this check.",
            scope="One re-confirmation for the next action of this job.",
            changes_design=False,
            attestation_required="I can see the current Minecraft view. It is the intended worksite, the player is safe, and it is safe to continue the approved step.",
        )

    def _request_approval(self, approval: Approval, job: dict[str, Any]) -> None:
        self.db.save_approval(approval.model_dump())
        with self._lock:
            self.pending_approval_id = approval.id
            self._approval_result = None
            self._wake_event.clear()
            self.state = "waiting_approval"
            self.owner = "ai"
            job["status"] = "waiting_approval"
            job["updated_at"] = now_iso()
            job["current_task"] = f"Waiting for approval: {approval.title}"
            self.db.save_job(job)
        self._log(
            f"Approval requested: {approval.title}",
            level="warn" if approval.risk_level in ("high", "critical") else "info",
            category="approval",
            project_id=approval.project_id,
            job_id=approval.job_id,
            data={"approval_id": approval.id, "kind": approval.kind, "risk_level": approval.risk_level, "scope": approval.scope},
        )
        self.hub.publish("approval", {"project_id": approval.project_id, "approval": approval.model_dump(), "pending": True})
        self._publish()
        while True:
            with self._lock:
                result = self._approval_result
                pending = self.pending_approval_id
                stop = self._stop_event.is_set() or self.state == "stopped"
                paused = self._pause_event.is_set() or self.state == "paused"
            if stop:
                raise EmergencyStopTriggered("Emergency stop active while waiting for approval")
            if paused:
                raise AutomationPaused("Paused while waiting for approval")
            if result is not None:
                break
            if self._browser_disconnected_too_long():
                raise AutomationPaused("Browser live connection was absent while waiting for approval. Automation paused safely.")
            self._wake_event.wait(0.1)
        with self._lock:
            self.pending_approval_id = None
            self._approval_result = None
        if not result.get("approved"):
            note = str(result.get("note") or "").strip()
            raise ApprovalRejected(note or "No reason given")
        with self._lock:
            if self.state == "waiting_approval":
                self.state = "running"
                job["status"] = "running"
                job["updated_at"] = now_iso()
                self.db.save_job(job)
        self._publish()

    def decide_approval(self, approval_id: str, *, approved: bool, attestation_confirmed: bool = False, note: str = "") -> dict[str, Any]:
        approval = self.db.get_approval(approval_id)
        if not approval:
            raise EngineError("Approval request not found", status=404, code="not_found")
        with self._lock:
            active = approval["status"] == "pending" and self.pending_approval_id == approval_id and self.state == "waiting_approval"
            project_id = self.project_id
            job_id = self.job_id
        if not active:
            raise EngineError("This approval request is no longer active. Review the current state and try again.", status=409, code="approval_stale")
        if approved and approval.get("attestation_required") and not attestation_confirmed:
            raise EngineError("This action requires you to confirm the attestation before it can run.", status=400, code="attestation_required")
        approval["status"] = "approved" if approved else "rejected"
        approval["decided_at"] = now_iso()
        approval["decision_note"] = redact(note)[:500]
        approval["attestation_confirmed"] = bool(attestation_confirmed)
        self.db.save_approval(approval)
        with self._lock:
            if self.pending_approval_id == approval_id:
                self._approval_result = {"approved": approved, "note": approval["decision_note"], "attestation_confirmed": bool(attestation_confirmed)}
                self._wake_event.set()
        self._log(
            f"Approval {'granted' if approved else 'rejected'}: {approval['title']}" + (f" — {approval['decision_note']}" if approval["decision_note"] else ""),
            level="success" if approved else "warn",
            category="approval",
            project_id=project_id,
            job_id=job_id,
            data={"approval_id": approval_id, "kind": approval["kind"], "attestation_confirmed": bool(attestation_confirmed)},
        )
        self.hub.publish("approval", {"project_id": project_id, "approval": approval, "pending": False})
        return approval

    def _expire_pending(self, reason: str) -> None:
        with self._lock:
            approval_id = self.pending_approval_id
            self.pending_approval_id = None
            self._approval_result = None
            self._wake_event.set()
        if not approval_id:
            return
        ap = self.db.get_approval(approval_id)
        if ap and ap["status"] == "pending":
            ap["status"] = "expired"
            ap["decided_at"] = now_iso()
            ap["decision_note"] = redact(reason)[:500]
            self.db.save_approval(ap)
            self._log(
                f"Pending approval expired: {ap['title']}",
                level="info",
                category="approval",
                project_id=ap["project_id"],
                job_id=ap.get("job_id"),
                data={"approval_id": approval_id, "kind": ap["kind"]},
            )
            self.hub.publish("approval", {"project_id": ap["project_id"], "approval": ap, "pending": False})

    # ---------------------------------------------------------------- start
    def _permission_gate(self) -> None:
        if self.backend.simulated:
            return
        perms = self.controller.permissions()
        missing = []
        if not perms.get("screen_recording"):
            missing.append("Screen Recording")
        if not perms.get("accessibility"):
            missing.append("Accessibility")
        if missing:
            raise EngineError(
                "macOS permissions missing: " + " and ".join(missing) + ". Open System Settings → Privacy & Security, enable them for the "
                "Terminal (or launcher) running this controller, then restart the controller.",
                status=409,
                code="permission_required",
                data={"permissions": perms},
            )
        if self.backend.name == "macos" and perms.get("load_error"):
            raise EngineError(f"The GUI backend could not start: {perms['load_error']}", status=409, code="backend_unavailable")

    def _update_phase_statuses(self, plan: Plan) -> None:
        exec_steps = [s for s in plan.steps if s.action is not None]
        for phase in plan.phases:
            ps = [s for s in exec_steps if s.phase_id == phase.id]
            if not ps:
                if phase.kind == "preparation":
                    phase.status = "completed" if (plan.mode == "creative" or plan.materials_ready) else "pending"
                else:
                    phase.status = "pending"
                continue
            if all(s.status == "completed" for s in ps):
                phase.status = "completed"
            elif any(s.status in ("in_progress", "completed") for s in ps):
                phase.status = "in_progress"
            else:
                phase.status = "pending"

    def _validate_ready(self, project_id: str) -> tuple[dict[str, Any], Plan]:
        project = self._require_project(project_id)
        plan_dict = self.db.get_project_plan(project_id)
        if plan_dict is None:
            raise EngineError("This project has no plan. Generate and review a plan first.", status=409, code="plan_missing")
        plan = Plan.model_validate(plan_dict)
        if plan.status != "approved" or not plan.approved_at:
            raise EngineError("The plan must be approved before automation can start.", status=409, code="plan_not_approved")
        if plan.mode != project["mode"]:
            raise EngineError("Project mode changed after the plan was generated. Regenerate or revise the plan.", status=409, code="mode_mismatch")
        if plan.blueprint_id:
            latest_bp = self.db.get_latest_blueprint(project_id)
            if not latest_bp or latest_bp.get("blueprint_id") != plan.blueprint_id or latest_bp.get("design_hash") != plan.blueprint_hash:
                raise EngineError(
                    "The voxel blueprint changed after this plan was approved. Review and approve the blueprint again before starting.",
                    status=409,
                    code="blueprint_stale",
                )
            if latest_bp.get("validation_errors"):
                raise EngineError("The blueprint has validation errors. Fix them before starting.", status=409, code="blueprint_invalid")
        if plan.mode == "survival":
            if not plan.materials_ready:
                raise EngineError(
                    "Survival materials are not marked ready. Finish the gathering checklist and click 'Ready to Build' first.",
                    status=409,
                    code="materials_not_ready",
                )
            unfinished = [m["name"] for m in plan.materials if m["role"] == "finish" and (m["remaining"] > 0 or m["status"] != "Ready")]
            if unfinished:
                raise EngineError("Materials still missing: " + ", ".join(unfinished[:8]), status=409, code="materials_not_ready")
        return project, plan

    def start_job(self, project_id: str, *, kind: str = "build") -> dict[str, Any]:
        project, plan = self._validate_ready(project_id)
        with self._state_lock:
            with self._lock:
                if self.state in ("running", "waiting_approval"):
                    raise EngineError("A job is already active.", status=409, code="job_active")
                if self.state == "stopped":
                    raise EngineError(
                        "Emergency stop is latched. Press Reset Stop, verify the world, then start again.",
                        status=409,
                        code="estop_latched",
                    )
                if self._thread is not None and self._thread.is_alive():
                    raise EngineError("The previous job is still stopping. Wait a moment and try again.", status=409, code="job_active")
                if self.state == "paused" and self.job_id:
                    raise EngineError("A paused job exists. Resume it or reset it before starting a new job.", status=409, code="job_paused")
            self._permission_gate()
            auto_cfg = self.auto_build_config()
            auto_enabled = bool(auto_cfg.get("enabled"))
            if auto_enabled:
                auto_bp = self.db.get_latest_blueprint(project_id)
                if not auto_bp or not auto_bp.get("blocks"):
                    raise EngineError(
                        "Auto-build needs a validated blueprint with blocks. Generate a blueprint or turn auto-build off.",
                        status=409,
                        code="auto_build_needs_blueprint",
                    )

            exec_steps = self._executable_steps(plan)
            first = next((i for i, s in enumerate(exec_steps) if s.status != "completed"), None)
            if first is None:
                raise EngineError(
                    "Every step in this plan is already completed. Revise the plan or generate a new one.",
                    status=409,
                    code="plan_completed",
                )
            # New run resumes at the first incomplete step. Any partial iteration is redone from its start.
            for s in exec_steps[first:]:
                s.status = "pending"
                s.completed_iterations = 0
            plan.completed_at = None
            plan.completion_note = ""
            plan.materials_ready = plan.materials_ready if plan.mode == "survival" else False
            self._update_phase_statuses(plan)
            plan.updated_at = now_iso()
            self.db.save_plan(plan.model_dump())
            total_actions = sum(s.repeat for s in exec_steps[first:])
            now = now_iso()
            job = Job(
                id=new_id("job"),
                project_id=project_id,
                plan_id=plan.id,
                kind="build" if kind == "build" else "gather",
                mode=plan.mode,
                status="running",
                plan_version=plan.version,
                current_step_index=first,
                step_index=first,
                repeat_index=0,
                current_phase_id=exec_steps[first].phase_id,
                current_step_id=exec_steps[first].id,
                total_actions_planned=total_actions,
                completed_step_ids=[s.id for s in exec_steps[:first]],
                started_at=now,
                updated_at=now,
                current_task=f"Starting: {exec_steps[first].title}",
            ).model_dump()
            job["plan_fingerprint"] = plan.approval_fingerprint()
            job["worksite_confirmed"] = False
            job["verified_hotbar_slot"] = None
            job["verified_hotbar_item"] = None
            job["manual_since_pause"] = False
            job["recovered_from_checkpoint"] = False
            job["auto_build_enabled"] = auto_enabled
            job["auto_approved"] = False
            job["auto_degrees_per_pixel"] = float(auto_cfg.get("degrees_per_pixel", 0.15))
            job["auto_pose"] = (
                {
                    "x": float(auto_cfg["x"]),
                    "y": float(auto_cfg["y"]),
                    "z": float(auto_cfg["z"]),
                    "yaw": float(auto_cfg["yaw"]),
                    "pitch": float(auto_cfg["pitch"]),
                }
                if auto_enabled
                else None
            )
            job["auto_last_target"] = None
            if auto_enabled:
                seeded: list[list[int]] = []
                for done_step in exec_steps[:first]:
                    if done_step.action is not None and done_step.action.action_type == "place_at_crosshair":
                        for coord in autobuild.parse_target_coords(done_step.target_hint or done_step.action.target_hint):
                            seeded.append([coord[0], coord[1], coord[2]])
                job["auto_placed"] = seeded
            else:
                job["auto_placed"] = []
            self.db.save_job(job)
            with self._lock:
                self._stop_event = threading.Event()
                self._pause_event = threading.Event()
                self._wake_event = threading.Event()
                self._approval_result = None
                self.pending_approval_id = None
                self.state = "running"
                self.owner = "ai"
                self.job_id = job["id"]
                self.project_id = project_id
                self.plan_id = plan.id
                self.pause_reason = ""
                self.stop_reason = ""
                self._attempts = {}
                self._last_post_sig = None
                self._pause_sig = None
                self._browser_absent_since = None
                self._last_proposed = None
                self._last_verification = None
                self._manual_stop_event.set()
            self.controller.set_guard(self._input_guard)
            self._log(
                f"Job started: {plan.title} ({plan.mode}, {total_actions} planned actions). Waiting for Minecraft focus; no input yet.",
                level="success",
                category="command",
                project_id=project_id,
                job_id=job["id"],
                data={"job_id": job["id"], "plan_id": plan.id, "total_actions": total_actions, "backend": self.backend.name, "simulated": self.backend.simulated},
            )
            if auto_enabled:
                self._log(
                    f"Auto-build is ON: start pose X: {float(auto_cfg['x']):.1f}, Y: {float(auto_cfg['y']):.1f}, Z: {float(auto_cfg['z']):.1f}, "
                    f"yaw {float(auto_cfg['yaw']):.0f}°, mouse scale {float(auto_cfg['degrees_per_pixel']):.2f}°/px. The job asks once for approval, then walks and places by itself.",
                    level="info",
                    category="command",
                    project_id=project_id,
                    job_id=job["id"],
                    data={"auto_build": True, "pose": job.get("auto_pose")},
                )
            self._thread = threading.Thread(target=self._worker, args=(job["id"], plan.id, project_id, False), name=f"mcb-worker-{job['id']}", daemon=True)
            self._worker_alive = True
            self._thread.start()
        self._publish()
        self.hub.publish("job", {"project_id": project_id, "job": job})
        return job

    # ---------------------------------------------------------------- pause
    def pause(self, reason: str = "Paused by user", *, manual: bool = False) -> dict[str, Any] | None:
        with self._lock:
            if self.state not in ("running", "waiting_approval"):
                return self.db.get_job(self.job_id) if self.job_id else None
            self._pause_event.set()
            self._wake_event.set()
            self.state = "paused"
            self.owner = "user"
            self.pause_reason = redact(reason)[:500]
            job = self.db.get_job(self.job_id) if self.job_id else None
            if job:
                job["status"] = "paused"
                job["pause_reason"] = self.pause_reason
                job["updated_at"] = now_iso()
                if manual:
                    job["manual_since_pause"] = True
                if job.get("auto_build_enabled"):
                    # Any pause ends the auto-build approval; resuming asks again.
                    job["auto_approved"] = False
                job["current_task"] = f"Paused: {self.pause_reason}"
                self.db.save_job(job)
            project_id, job_id = self.project_id, self.job_id
            if self._last_post_sig is not None:
                self._pause_sig = list(self._last_post_sig)
        self.controller.release_all()
        self._expire_pending(self.pause_reason)
        self._log(
            f"Paused: {self.pause_reason}",
            level="warn",
            category="pause",
            project_id=project_id,
            job_id=job_id,
            data={"manual": manual},
        )
        cp = self._checkpoint_safe()
        self.hub.publish("pause", {"project_id": project_id, "job_id": job_id, "reason": self.pause_reason})
        self._publish()
        if self._thread is not None and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)
        return job

    def resume(self, *, confirm: bool = False, note: str = "") -> dict[str, Any]:
        with self._state_lock:
            with self._lock:
                if self.state == "stopped":
                    raise EngineError("Emergency stop is latched. Reset the stop before continuing.", status=409, code="estop_latched")
                if self.state != "paused" or not self.job_id:
                    raise EngineError("There is no paused job to resume.", status=409, code="not_paused")
                if self._thread is not None and self._thread.is_alive():
                    raise EngineError("The job is still finishing its pause. Try again in a moment.", status=409, code="busy")
                job_id, plan_id, project_id = self.job_id, self.plan_id, self.project_id
            job = self.db.get_job(job_id)
            project, plan = self._validate_ready(project_id)
            if not job or job["status"] != "paused":
                raise EngineError("The paused job could not be loaded.", status=409, code="not_paused")
            if job["plan_id"] != plan.id or job.get("plan_fingerprint") != plan.approval_fingerprint():
                raise EngineError(
                    "The plan changed after this job started. Start a new job instead of resuming this one.",
                    status=409,
                    code="plan_changed",
                )
            self._permission_gate()
            try:
                meta, img = self._capture(project_id, job_id, "resume-check")
            except PermissionMissingError as exc:
                raise EngineError(str(exc), status=409, code="permission_required") from exc
            except ScreenCaptureError as exc:
                raise EngineError(str(exc), status=409, code="screenshot_failed") from exc
            sig = coarsened_signature(img)
            prev = self._pause_sig
            diff = signature_diff(prev, sig) if prev else None
            threshold = self.config.scene_change_threshold
            reasons: list[str] = []
            if job.get("manual_since_pause"):
                reasons.append("Manual control was used since the last verified action.")
            if job.get("recovered_from_checkpoint"):
                reasons.append("This job was recovered from a checkpoint after a restart.")
            if diff is not None and diff > threshold:
                reasons.append(f"The visible game view differs from the paused view (change score {diff:.2f}).")
            needs_confirm = bool(reasons)
            if needs_confirm and not confirm:
                self._log(
                    "Resume needs confirmation: " + " ".join(reasons),
                    level="warn",
                    category="pause",
                    project_id=project_id,
                    job_id=job_id,
                    data={"screenshot_id": meta["id"], "change_score": diff},
                )
                self._publish()
                raise ConfirmationRequired(
                    " ".join(reasons) + " Check the fresh screenshot, confirm the correct world and worksite, then resume.",
                    data={
                        "reasons": reasons,
                        "screenshot_id": meta["id"],
                        "change_score": diff,
                        "checkpoint": self.db.latest_checkpoint(job_id=job_id),
                    },
                )
            if needs_confirm and confirm:
                self._log(
                    "User confirmed world and worksite before resuming. " + " ".join(reasons),
                    level="info",
                    category="approval",
                    project_id=project_id,
                    job_id=job_id,
                    data={"note": redact(note)[:500], "screenshot_id": meta["id"]},
                )
            with self._lock:
                self.pause_reason = ""
                self._pause_event = threading.Event()
                self._stop_event = threading.Event()
                self._wake_event = threading.Event()
                self._approval_result = None
                self.pending_approval_id = None
                self.state = "running"
                self.owner = "ai"
                self._attempts = {}
                self._last_post_sig = sig
                self._pause_sig = None
                self._browser_absent_since = None
                self._manual_stop_event.set()
                if job.get("auto_build_enabled"):
                    cfg = self.auto_build_config()
                    job["auto_pose"] = {
                        "x": float(cfg["x"]),
                        "y": float(cfg["y"]),
                        "z": float(cfg["z"]),
                        "yaw": float(cfg["yaw"]),
                        "pitch": float(cfg["pitch"]),
                    }
                    job["auto_degrees_per_pixel"] = float(cfg.get("degrees_per_pixel", 0.15))
                    job["auto_approved"] = False
                job["status"] = "running"
                job["pause_reason"] = ""
                job["manual_since_pause"] = False
                job["recovered_from_checkpoint"] = False
                job["updated_at"] = now_iso()
                job["current_task"] = "Resuming after verification"
                self.db.save_job(job)
            self.controller.set_guard(self._input_guard)
            self._log("Job resumed. Fresh screenshot captured and inputs re-armed.", level="success", category="command", project_id=project_id, job_id=job_id)
            self._thread = threading.Thread(target=self._worker, args=(job_id, plan_id, project_id, True), name=f"mcb-worker-{job_id}", daemon=True)
            self._worker_alive = True
            self._thread.start()
        self._publish()
        self.hub.publish("job", {"project_id": project_id, "job": job})
        return job

    # --------------------------------------------------------- emergency stop
    def emergency_stop(self, reason: str = "Emergency stop pressed") -> dict[str, Any]:
        """Immediate local stop. Independent of browser, AI, speech and network state."""
        with self._lock:
            already_stopped = self.state == "stopped"
            self._stop_event.set()
            self._pause_event.set()
            self._wake_event.set()
            self.state = "stopped"
            self.owner = "user"
            self.stop_reason = redact(reason)[:300]
            project_id, job_id = self.project_id, self.job_id
            manual_event = self._manual_stop_event
            manual_event.set()
            job = self.db.get_job(job_id) if job_id else None
            active_job = bool(job and job["status"] in ("running", "waiting_approval", "paused"))
            if active_job and job:
                job["status"] = "stopped"
                job["pause_reason"] = self.stop_reason
                job["ended_at"] = now_iso()
                job["updated_at"] = now_iso()
                job["current_task"] = f"Stopped: {self.stop_reason}"
                self.db.save_job(job)
            # Clear any approval so no later code can mistake it for approved.
            approval_result = self._approval_result
            self._approval_result = None
        released = self.controller.release_all()
        self._expire_pending("Emergency stop: " + self.stop_reason)
        if not already_stopped:
            self._log(
                f"EMERGENCY STOP: {self.stop_reason}. Released inputs: keys={released['keys']} buttons={released['buttons']}. Job stopped. Automation is latched off.",
                level="error",
                category="stop",
                project_id=project_id,
                job_id=job_id,
                data={"reason": self.stop_reason, "released": released, "latched": True},
            )
        self._checkpoint_safe()
        self.hub.publish("stop", {"project_id": project_id, "job_id": job_id, "reason": self.stop_reason, "latched": True})
        self._publish()
        return {"state": self.state, "reason": self.stop_reason, "released": released, "job_id": job_id}

    def reset_stop(self) -> dict[str, Any]:
        with self._lock:
            if self.state != "stopped":
                raise EngineError("Emergency stop is not latched.", status=409, code="not_stopped")
            thread = self._thread
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=2.0)
        with self._lock:
            if thread is not None and thread.is_alive():
                raise EngineError("The stopped job is still unwinding. Try again.", status=409, code="busy")
            self._stop_event = threading.Event()
            self._pause_event = threading.Event()
            self._wake_event = threading.Event()
            self.state = "idle"
            self.owner = "user"
            self.job_id = None
            self.project_id = None
            self.plan_id = None
            self.pending_approval_id = None
            self._approval_result = None
            self.pause_reason = "Emergency stop reset by user. No job resumed automatically."
            self.stop_reason = ""
            if self._thread is not None and not self._thread.is_alive():
                self._thread = None
            project_id = None
        self.controller.release_all()
        self.controller.set_guard(self._input_guard)
        self._log(
            "Emergency stop latch reset by explicit user action. Nothing resumed automatically; verify the world and start again.",
            level="warn",
            category="stop",
            project_id=project_id,
            data={},
        )
        self._publish()
        return self.status()

    # --------------------------------------------------------------- worker
    def _worker(self, job_id: str, plan_id: str, project_id: str, resume: bool) -> None:
        try:
            if not resume:
                self._wait_for_game_focus(FOCUS_WAIT_SECONDS, "job start")
            while True:
                self._check_interrupt()
                job = self.db.get_job(job_id)
                plan_dict = self.db.get_plan(plan_id)
                if not job or not plan_dict:
                    raise HelpPause("Job or plan disappeared from local storage.")
                if job["status"] in ("stopped", "completed"):
                    return
                plan = Plan.model_validate(plan_dict)
                if plan.status != "approved":
                    raise HelpPause("Plan approval is no longer valid. Review and approve the plan, then start a new job.")
                if job.get("plan_fingerprint") != plan.approval_fingerprint():
                    raise HelpPause("The plan changed after this job started. Start a new job instead.")
                if plan.mode == "survival" and not plan.materials_ready:
                    raise HelpPause("Survival materials are no longer marked ready.")
                exec_steps = self._executable_steps(plan)
                if job.get("step_index", 0) >= len(exec_steps):
                    self._complete_job(job, plan)
                    return
                step = exec_steps[job["step_index"]]
                if step.status == "completed":
                    job["step_index"] += 1
                    job["repeat_index"] = 0
                    job["updated_at"] = now_iso()
                    self.db.save_job(job)
                    continue
                if not job.get("worksite_confirmed"):
                    self._request_approval(self._worksite_approval(job, plan), job)
                    self._wait_for_game_focus(FOCUS_WAIT_SECONDS, "after worksite approval")
                    job = self.db.get_job(job_id)
                    job["worksite_confirmed"] = True
                    job["updated_at"] = now_iso()
                    self.db.save_job(job)
                    prev_phase = self._current_phase_title(plan, step)
                    self._log(
                        "Worksite confirmed. Proceeding with approved plan at the marked location." + (f" Phase: {prev_phase}" if prev_phase else ""),
                        level="success",
                        category="approval",
                        project_id=project_id,
                        job_id=job_id,
                    )
                # Emergency-release self-test before any gameplay input in this engine session.
                if not self._selftest_passed:
                    self._wait_for_game_focus(FOCUS_WAIT_SECONDS, "self-test")
                    self._check_interrupt()
                    try:
                        result = self.controller.self_test_release()
                    except AutomationError as exc:
                        raise HelpPause(f"Emergency-release self-test failed: {exc}") from exc
                    self._selftest_passed = True
                    self._log(
                        "Emergency-release self-test passed: a harmless Shift (sneak) hold was released through the same path used by Stop. Any keys left held: none.",
                        level="success",
                        category="safety",
                        project_id=project_id,
                        job_id=job_id,
                        data=result,
                    )
                    self._publish()
                self._execute_iteration(job, plan, step, exec_steps)
        except EmergencyStopTriggered:
            # emergency_stop() already persisted state, checkpoint and log.
            pass
        except AutomationPaused as exc:
            # If the pause came from the browser guard, make sure it is latched as paused.
            self.pause(str(exc) or "Paused")
        except ApprovalRejected as exc:
            self.pause(f"Approval rejected: {exc}")
        except FocusLostError as exc:
            self.pause(str(exc))
        except FailSafeTriggered as exc:
            self.emergency_stop("PyAutoGUI fail-safe triggered")
        except HelpPause as exc:
            self.pause(str(exc))
        except EngineError as exc:
            self.pause(f"Paused for safety: {exc.message}")
        except Exception as exc:  # never continue blindly after an unexpected error
            detail = f"{type(exc).__name__}: {str(exc)[:240]}"
            self._log(f"Unexpected engine error: {detail}", level="error", category="error", project_id=project_id, job_id=job_id, data={"trace": traceback.format_exc()[-1500:]})
            self.pause(f"Paused after error: {detail}")
        finally:
            try:
                self.controller.release_all()
            except Exception:
                pass
            with self._lock:
                self._worker_alive = False
                if self._thread is threading.current_thread():
                    self._thread = None
            self._publish()

    def _current_phase_title(self, plan: Plan, step: PlanStep | None) -> str:
        phase = self._phase_for_step(plan, step) if step else None
        return phase["title"] if phase else ""

    def _ensure_game_focused_now(self) -> None:
        self._check_interrupt()
        focus = self.controller.current_focus()
        if not focus.get("is_game"):
            raise FocusLostError(
                f"Focus left Minecraft (now on '{focus.get('name', 'Unknown')}'). Automation paused and released inputs."
            )

    def _maybe_scene_confirmation(self, job: dict[str, Any], plan: Plan, image: Image.Image, *, check: bool = True) -> None:
        if not check or self._last_post_sig is None:
            return
        sig = coarsened_signature(image)
        diff = signature_diff(self._last_post_sig, sig)
        if diff <= self.config.scene_change_threshold:
            return
        approval = self._view_change_approval(
            job,
            plan,
            f"The visible view changed since the last verified action (change score {diff:.2f}, threshold {self.config.scene_change_threshold:.2f}).",
        )
        self._request_approval(approval, job)
        self._wait_for_game_focus(FOCUS_WAIT_SECONDS, "after view-change confirmation")
        self._log("User confirmed the changed view; continuing the current step.", level="info", category="approval", project_id=plan.project_id, job_id=job["id"])

    def _execute_iteration(self, job: dict[str, Any], plan: Plan, step: PlanStep, exec_steps: list[PlanStep]) -> None:
        assert step.action is not None
        job_id, project_id = job["id"], plan.project_id
        repeat_index = int(job.get("repeat_index", 0))
        repeat_total = step.repeat
        job["current_phase_id"] = step.phase_id
        job["current_step_id"] = step.id
        job["current_task"] = f"{step.title}" + (f" ({repeat_index + 1}/{repeat_total})" if repeat_total > 1 else "")
        if step.status == "pending":
            step.status = "in_progress"
            self._update_phase_statuses(plan)
            plan.updated_at = now_iso()
            self.db.save_plan(plan.model_dump())
        job["updated_at"] = now_iso()
        self.db.save_job(job)

        self._ensure_game_focused_now()
        try:
            pre_meta, pre_img = self._capture(project_id, job_id, "pre")
        except (PermissionMissingError, ScreenCaptureError) as exc:
            raise HelpPause(f"Screenshot failed before action: {exc}") from exc
        self._maybe_scene_confirmation(job, plan, pre_img)

        # Validate before approvals or input.
        auto_place = bool(job.get("auto_build_enabled")) and step.action.action_type == "place_at_crosshair"
        validate_target = step.action.model_copy(update={"guided_aim": False}) if auto_place else step.action
        validation = validate_action(
            validate_target,
            plan.mode,
            calibration=self._calibration(),
            verified_hotbar_slot=job.get("verified_hotbar_slot"),
            verified_hotbar_item=job.get("verified_hotbar_item"),
        )
        if not validation.ok:
            raise HelpPause("Action rejected by safety validation: " + "; ".join(validation.errors))
        assert validation.action is not None
        action = validation.action
        if not auto_place:
            # Keep a copy of the approved/validated action in the plan when params are normalized.
            # Auto-build keeps the approved plan unchanged so its fingerprint stays valid.
            step.action = action

        needs_approval = bool(validation.requires_approval)
        batch_steps = list(job.get("batch_approved_steps") or [])
        batch_covered = (
            needs_approval
            and action.action_type == "place_at_crosshair"
            and validation.approval_kind == "aim"
            and step.id in batch_steps
        )
        auto_place = auto_place and action.action_type == "place_at_crosshair"
        auto_needs_approval = auto_place and not job.get("auto_approved")
        if auto_needs_approval:
            approval = self._auto_build_approval(job, plan, step, validation, repeat_index, repeat_total)
            self._last_proposed = {"action": action.model_dump(), "step_id": step.id, "repeat_index": repeat_index}
            self._log(
                f"Auto-build approval requested for '{step.title}'.",
                level="info",
                category="action",
                project_id=project_id,
                job_id=job_id,
                data={"action_id": action.action_id, "action_type": action.action_type, "risk": validation.risk_level, "repeat_index": repeat_index, "repeat_total": repeat_total, "auto_build": True},
            )
            self._request_approval(approval, job)
            job["auto_approved"] = True
            expected_slot = action.parameters.get("expected_slot")
            if expected_slot is not None:
                job["verified_hotbar_slot"] = int(expected_slot)
                job["verified_hotbar_item"] = action.parameters.get("expected_item")
                job["hotbar_verification"] = "user_attestation"
            job["updated_at"] = now_iso()
            self.db.save_job(job)
            self._log(
                "Auto-build approved. It will move the character and place all remaining blocks until a check fails, you pause, or you stop.",
                level="success",
                category="approval",
                project_id=project_id,
                job_id=job_id,
            )
            # User approved in the browser. Wait for them to switch back to Minecraft before any input.
            self._wait_for_game_focus(FOCUS_WAIT_SECONDS, "after approval")
            self._check_interrupt()
            self._ensure_game_focused_now()
            # Fresh pre-action screenshot after approval wait, in case the world changed.
            try:
                pre_meta, pre_img = self._capture(project_id, job_id, "pre-approved")
            except (PermissionMissingError, ScreenCaptureError) as exc:
                raise HelpPause(f"Screenshot failed after approval: {exc}") from exc
            self._maybe_scene_confirmation(job, plan, pre_img, check=True)
        elif needs_approval and not batch_covered and not auto_place:
            approval = self._action_approval(job, plan, step, validation, repeat_index, repeat_total)
            self._last_proposed = {"action": action.model_dump(), "step_id": step.id, "repeat_index": repeat_index}
            self._log(
                f"Proposed action: {action.description or step.title}",
                level="info",
                category="action",
                project_id=project_id,
                job_id=job_id,
                data={"action_id": action.action_id, "action_type": action.action_type, "risk": validation.risk_level, "repeat_index": repeat_index, "repeat_total": repeat_total},
            )
            self._request_approval(approval, job)
            if action.action_type == "place_at_crosshair" and validation.approval_kind == "aim" and repeat_total > repeat_index + 1:
                if step.id not in batch_steps:
                    batch_steps.append(step.id)
                job["batch_approved_steps"] = batch_steps
                self._log(
                    f"Approval covers the remaining {repeat_total - repeat_index - 1} placement(s) in '{step.title}'. The job will continue until the step completes or a check fails.",
                    level="info",
                    category="approval",
                    project_id=project_id,
                    job_id=job_id,
                )
                job["updated_at"] = now_iso()
                self.db.save_job(job)
            # User approved in the browser. Wait for them to switch back to Minecraft before any input.
            self._wait_for_game_focus(FOCUS_WAIT_SECONDS, "after approval")
            self._check_interrupt()
            self._ensure_game_focused_now()
            # Fresh pre-action screenshot after approval wait, in case the world changed.
            try:
                pre_meta, pre_img = self._capture(project_id, job_id, "pre-approved")
            except (PermissionMissingError, ScreenCaptureError) as exc:
                raise HelpPause(f"Screenshot failed after approval: {exc}") from exc
            self._maybe_scene_confirmation(job, plan, pre_img, check=True)
            if action.action_type == "place_at_crosshair":
                expected_slot = action.parameters.get("expected_slot")
                expected_item = action.parameters.get("expected_item")
                if expected_slot is not None:
                    job["verified_hotbar_slot"] = int(expected_slot)
                    job["verified_hotbar_item"] = expected_item
                    job["hotbar_verification"] = "user_attestation"
                    self._log(
                        f"Hotbar slot {expected_slot} ({expected_item or 'planned item'}) verified by your approval attestation before placement.",
                        level="success",
                        category="approval",
                        project_id=project_id,
                        job_id=job_id,
                    )
                    job["updated_at"] = now_iso()
                    self.db.save_job(job)
            # Approval was consumed; never reuse it.
        else:
            self._log(
                f"Executing routine step: {step.title}" + (" (covered by the batch approval for this step)" if batch_covered else " (covered by the auto-build approval)" if auto_place else ""),
                level="info",
                category="action",
                project_id=project_id,
                job_id=job_id,
                data={"action_id": action.action_id, "action_type": action.action_type, "risk": validation.risk_level, "batch_approved": batch_covered},
            )

        self._check_interrupt()
        self._ensure_game_focused_now()
        executed_ok = False
        exec_error: Exception | None = None
        try:
            if auto_place:
                self._execute_auto_placement(job, step, action, repeat_index, plan)
            else:
                self._execute_primitives(action, self._calibration())
            executed_ok = True
        except (EmergencyStopTriggered, AutomationPaused, FocusLostError, FailSafeTriggered) as exc:
            exec_error = exc
        except AutomationError as exc:
            exec_error = exc
        except Exception as exc:
            exec_error = exc
        finally:
            released = self.controller.release_all()
        if exec_error is not None:
            self._log(
                f"Action interrupted during input execution: {type(exec_error).__name__}: {str(exec_error)[:200]}. All inputs released: {released}.",
                level="warn",
                category="input",
                project_id=project_id,
                job_id=job_id,
            )
            if isinstance(exec_error, (EmergencyStopTriggered, AutomationPaused, FocusLostError, FailSafeTriggered)):
                raise exec_error
            raise HelpPause(f"Input error: {exec_error}") from exec_error
        if action.action_type == "look" and job.get("auto_build_enabled") and job.get("auto_pose"):
            # Keep the estimated camera direction in step with inspection turns.
            pose = dict(job["auto_pose"])
            dpp = float(job.get("auto_degrees_per_pixel", 0.15))
            pose["yaw"] = autobuild.wrap_angle(float(pose.get("yaw", 0.0)) + float(action.parameters.get("dx", 0)) * dpp)
            pose["pitch"] = max(-90.0, min(90.0, float(pose.get("pitch", 0.0)) + float(action.parameters.get("dy", 0)) * dpp))
            job["auto_pose"] = pose
            job["updated_at"] = now_iso()
            self.db.save_job(job)

        # New screenshot after release, then verify.
        self._check_interrupt()
        try:
            post_meta, post_img = self._capture(project_id, job_id, "post")
        except (PermissionMissingError, ScreenCaptureError) as exc:
            raise HelpPause(f"Screenshot failed after action; result cannot be verified: {exc}") from exc

        verification = self._verify(action, pre_img, post_img, pre_meta["id"], post_meta["id"])
        post_sig = coarsened_signature(post_img)
        self._last_post_sig = post_sig
        self._last_verification = verification
        job["last_verification"] = verification
        now = now_iso()

        if not verification["verified"]:
            # A failed check cancels any batch approval for this step; the next try needs a fresh approval.
            batch_steps = list(job.get("batch_approved_steps") or [])
            if step.id in batch_steps:
                job["batch_approved_steps"] = [sid for sid in batch_steps if sid != step.id]
            if job.get("auto_build_enabled"):
                # A failed check cancels the auto-build approval; the next try asks again.
                job["auto_approved"] = False
                job["auto_last_target"] = None
            attempt_key = f"{step.id}:{repeat_index}"
            self._attempts[attempt_key] = self._attempts.get(attempt_key, 0) + 1
            attempt = self._attempts[attempt_key]
            job["errors"] = int(job.get("errors", 0)) + 1
            job["updated_at"] = now
            self.db.save_job(job)
            self._log(
                f"Verification FAILED for '{step.title}' (attempt {attempt} of {MAX_VERIFICATION_RETRIES + 1}): {verification['detail']}",
                level="error",
                category="verification",
                project_id=project_id,
                job_id=job_id,
                data={"verification": verification, "step_id": step.id, "repeat_index": repeat_index, "attempt": attempt},
            )
            if attempt > MAX_VERIFICATION_RETRIES:
                raise HelpPause(
                    f"Verification failed {attempt} times for '{step.title}'. Paused for help; the action is not marked complete. "
                    "Check the game view, inventory and aim point, then resume or revise the plan."
                )
            self._log(
                "Bounded retry: " + ("the gated action needs a fresh approval." if needs_approval else "retrying this safe, reversible step."),
                level="warn",
                category="recovery",
                project_id=project_id,
                job_id=job_id,
                data={"attempt": attempt, "max_attempts": MAX_VERIFICATION_RETRIES + 1},
            )
            self._save_checkpoint(job, plan, screenshot_id=post_meta["id"], last_action=action, verification=verification)
            self._publish()
            return

        # Verified: update progress and checkpoint.
        self._attempts.pop(f"{step.id}:{repeat_index}", None)
        job["verified_actions"] = int(job.get("verified_actions", 0)) + 1
        label = step.title + (f" — block {repeat_index + 1} of {repeat_total}" if repeat_total > 1 else "")
        job["last_verified_action"] = label
        job["last_verification"] = verification
        self._last_verified_action = label
        if auto_place and job.get("auto_last_target"):
            placed_list = [list(p) for p in (job.get("auto_placed") or [])]
            if job["auto_last_target"] not in placed_list:
                placed_list.append(list(job["auto_last_target"]))
            job["auto_placed"] = placed_list
            job["auto_last_target"] = None

        if action.action_type == "creative_select_block":
            slot = int(action.parameters["hotbar_slot"])
            job["verified_hotbar_slot"] = slot
            job["verified_hotbar_item"] = action.parameters.get("block")
            job["hotbar_verification"] = verification["method"]
            self._log(
                f"Hotbar slot {slot} set to {action.parameters.get('block')} (verified by {verification['method']}).",
                level="success",
                category="verification",
                project_id=project_id,
                job_id=job_id,
            )
        elif action.action_type == "select_hotbar_slot":
            # Pressing a number selects a slot, but does not verify its item for Survival placement.
            if job.get("verified_hotbar_slot") != action.parameters.get("slot"):
                job["verified_hotbar_slot"] = None
                job["verified_hotbar_item"] = None
                job["hotbar_verification"] = None

        step.completed_iterations = max(step.completed_iterations, repeat_index + 1)
        completed_phase: Phase | None = None
        step_completed = step.completed_iterations >= repeat_total
        if step_completed:
            step.status = "completed"
            if step.id not in job["completed_step_ids"]:
                job["completed_step_ids"].append(step.id)
            job["step_index"] = int(job["step_index"]) + 1
            job["repeat_index"] = 0
            if job["step_index"] < len(exec_steps):
                next_step = exec_steps[job["step_index"]]
                job["current_step_id"] = next_step.id
                job["current_phase_id"] = next_step.phase_id
                job["current_task"] = f"Next: {next_step.title}"
            else:
                job["current_task"] = "All steps executed; finishing verification"
        else:
            step.status = "in_progress"
            job["repeat_index"] = repeat_index + 1
            job["current_task"] = f"{step.title} ({repeat_index + 2}/{repeat_total})"
        old_phase_status = {p.id: p.status for p in plan.phases}
        self._update_phase_statuses(plan)
        for p in plan.phases:
            if old_phase_status.get(p.id) != "completed" and p.status == "completed" and any(s.phase_id == p.id and s.action is not None for s in plan.steps):
                completed_phase = p
        plan.updated_at = now
        job["updated_at"] = now
        self.db.save_plan(plan.model_dump())
        self.db.save_job(job)
        self._log(
            f"Verified: {label} — {verification['detail']}",
            level="success",
            category="verification",
            project_id=project_id,
            job_id=job_id,
            data={"action_id": action.action_id, "action_type": action.action_type, "verification": verification, "step_id": step.id, "repeat_index": repeat_index},
        )
        self.hub.publish("plan", {"project_id": project_id, "plan_id": plan.id, "version": plan.version, "reason": "step_progress"})
        self.hub.publish("job", {"project_id": project_id, "job": job})
        self._save_checkpoint(job, plan, screenshot_id=post_meta["id"], last_action=action, verification=verification)
        if completed_phase is not None:
            self._log(
                f"Phase complete: {completed_phase.title}",
                level="success",
                category="progress",
                project_id=project_id,
                job_id=job_id,
                data={"phase_id": completed_phase.id, "verified_actions": job["verified_actions"]},
            )
            self._trigger_suggestion("phase_complete", project_id)
        if step.action and step.action.action_type in ("place_at_crosshair", "remove_at_crosshair", "mine_at_crosshair") and step_completed:
            self._trigger_suggestion("placement_batch", project_id)
        self._publish()

    # ----------------------------------------------------------- auto-build
    def _auto_build_approval(self, job: dict[str, Any], plan: Plan, step: PlanStep, validation: ValidationResult, repeat_index: int, repeat_total: int) -> Approval:
        action = validation.action
        assert action is not None
        item = str(action.parameters.get("expected_item", "block")).replace("minecraft:", "").replace("_", " ")
        pose = job.get("auto_pose") or {}
        try:
            px, py, pz, yaw = float(pose.get("x", 0)), float(pose.get("y", 0)), float(pose.get("z", 0)), float(pose.get("yaw", 0))
        except (TypeError, ValueError):
            px = py = pz = yaw = 0.0
        display_target = readable_target_hint(step.target_hint or action.target_hint) or step.title
        dpp = float(job.get("auto_degrees_per_pixel", 0.15))
        return self._approval_model(
            project_id=plan.project_id,
            job_id=job["id"],
            step_id=step.id,
            action_id=action.action_id,
            kind="action",
            title="Auto-build: move player and place all blocks",
            proposed_action=(
                "Auto-build walks the character along the outside edge of the blueprint footprint and places every planned block with normal W, mouse and right-click input. "
                f"Start pose: X: {px:.1f}, Y: {py:.1f}, Z: {pz:.1f}, facing yaw {yaw:.0f}°. Mouse scale: {dpp:.2f}° per pixel. "
                f"Next block ({item}):\n{display_target}"
            ),
            reason="Auto-build uses one approval for all remaining character moves and placements until a check fails, you pause, or you stop.",
            expected_outcome="The character walks to reachable spots beside the footprint, aims at each planned block and right-clicks once. Each placement still needs a visible screenshot change; a failed check cancels this approval and asks again.",
            location=f"Outside the blueprint footprint, starting at X: {px:.1f}, Y: {py:.1f}, Z: {pz:.1f}",
            risk_level="medium",
            reversibility="reversible if corrected by the job; removing existing blocks needs separate approval",
            scope=f"All remaining auto-build placements from block {repeat_index + 1} of '{step.title}' to the end of the job.",
            changes_design=False,
            attestation_required=(
                "I confirm Minecraft shows the player on flat ground outside the build footprint with the build in front, and the entered position, facing and mouse scale are correct. "
                "I will check the first blocks because auto-build estimates the player position from its own moves after it starts."
            ),
        )

    def _auto_sleep(self, seconds: float) -> None:
        deadline = time.monotonic() + max(0.0, float(seconds))
        while True:
            self._check_interrupt()
            left = deadline - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.03, left))

    def _auto_look(self, pose: dict[str, Any], delta_yaw: float, delta_pitch: float, dpp: float) -> None:
        """Turn the camera with bounded relative mouse moves and track the estimated yaw and pitch."""
        rem_x = int(round(float(delta_yaw) / dpp))
        rem_y = int(round(float(delta_pitch) / dpp))
        while rem_x or rem_y:
            self._check_interrupt()
            cx = max(-autobuild.LOOK_DX_LIMIT, min(autobuild.LOOK_DX_LIMIT, rem_x))
            cy = max(-autobuild.LOOK_DY_LIMIT, min(autobuild.LOOK_DY_LIMIT, rem_y))
            if cx == 0 and cy == 0:
                return
            self.controller.move_rel(cx, cy)
            pose["yaw"] = round(autobuild.wrap_angle(float(pose.get("yaw", 0.0)) + cx * dpp), 3)
            pose["pitch"] = round(max(-89.0, min(89.0, float(pose.get("pitch", 0.0)) + cy * dpp)), 3)
            rem_x -= cx
            rem_y -= cy
            self._auto_sleep(0.03)

    def _auto_walk_to(self, pose: dict[str, Any], wx: float, wz: float, dpp: float) -> None:
        """Face a waypoint and hold W for the estimated walk time, then update the estimated position."""
        dx = float(wx) - float(pose["x"])
        dz = float(wz) - float(pose["z"])
        dist = math.hypot(dx, dz)
        if dist < 0.08:
            return
        want_yaw = autobuild.wrap_angle(math.degrees(math.atan2(-dx, dz)))
        self._auto_look(pose, autobuild.wrap_angle(want_yaw - float(pose.get("yaw", 0.0))), -float(pose.get("pitch", 0.0)), dpp)
        hold_total = int(round(dist * 1000.0 / autobuild.WALK_BLOCKS_PER_SECOND + autobuild.WALK_START_BONUS_MS))
        hold_total = max(autobuild.MIN_HOLD_MS, hold_total)
        chunks = max(1, int(math.ceil(hold_total / 950.0)))
        per = min(autobuild.MAX_HOLD_MS, max(autobuild.MIN_HOLD_MS, int(round(hold_total / chunks))))
        for _ in range(chunks):
            self._check_interrupt()
            self.controller.hold_key("w", per, guard=self._input_guard)
            self._auto_sleep(0.06)
        yaw_rad = math.radians(float(pose.get("yaw", 0.0)))
        pose["x"] = round(float(pose["x"]) - math.sin(yaw_rad) * dist, 3)
        pose["z"] = round(float(pose["z"]) + math.cos(yaw_rad) * dist, 3)
        self._auto_sleep(0.05)

    def _execute_auto_placement(self, job: dict[str, Any], step: PlanStep, action: ActionProposal, repeat_index: int, plan: Plan) -> None:
        """Walk the character to a reachable ring spot, aim at the next blueprint block and place it once."""
        job_id, project_id = job["id"], plan.project_id
        targets = autobuild.parse_target_coords(step.target_hint or action.target_hint)
        if repeat_index >= len(targets):
            raise HelpPause(
                f"Auto-build could not read the target coordinate for '{step.title}' ({repeat_index + 1} of {step.repeat}). Check the plan target coordinates."
            )
        target = targets[repeat_index]
        bp = self.db.get_latest_blueprint(project_id)
        if not bp or not bp.get("blocks"):
            raise HelpPause("Auto-build needs a validated blueprint with blocks.")
        blocks: list[tuple[int, int, int]] = []
        for item in bp["blocks"]:
            world = item.get("world") or {}
            blocks.append((int(world.get("x", 0)), int(world.get("y", 0)), int(world.get("z", 0))))
        if target not in blocks:
            raise HelpPause(
                f"Auto-build target X: {target[0]}, Y: {target[1]}, Z: {target[2]} is not in the current blueprint. Regenerate the plan or turn auto-build off."
            )
        pose_raw = job.get("auto_pose")
        if not isinstance(pose_raw, dict):
            raise HelpPause("Auto-build has no start pose. Enter the player position, facing and mouse scale, then start a new job or resume.")
        pose = {key: float(pose_raw.get(key, 0.0) or 0.0) for key in ("x", "y", "z", "yaw", "pitch")}
        placed = [
            (int(p[0]), int(p[1]), int(p[2]))
            for p in (job.get("auto_placed") or [])
            if isinstance(p, (list, tuple)) and len(p) == 3
        ]
        plan_data = autobuild.plan_placement(pose, target, blocks, placed)
        if plan_data.get("error"):
            raise HelpPause(
                f"Auto-build cannot reach block X: {target[0]}, Y: {target[1]}, Z: {target[2]} from the estimated player pose "
                f"X: {pose['x']:.1f}, Y: {pose['y']:.1f}, Z: {pose['z']:.1f}. Move the player next to the footprint on flat ground, update the start pose, then resume."
            )
        dpp = max(0.01, float(job.get("auto_degrees_per_pixel", 0.15)))
        for wx, wz in plan_data["waypoints"]:
            self._auto_walk_to(pose, float(wx), float(wz), dpp)
        needs_jump = bool(plan_data.get("needs_jump"))
        eye = (
            float(pose["x"]),
            float(pose["y"]) + autobuild.EYE_HEIGHT + (autobuild.JUMP_EYE_GAIN if needs_jump else 0.0),
            float(pose["z"]),
        )
        want_yaw, want_pitch = autobuild.aim_angles(eye, plan_data["aim_point"])
        self._auto_look(pose, autobuild.wrap_angle(want_yaw - float(pose["yaw"])), want_pitch - float(pose["pitch"]), dpp)
        self._auto_sleep(0.12)
        self._check_interrupt()
        if needs_jump:
            # Jump so the eye rises above the aimed top face, then click near the apex.
            self.controller.tap("space", 1)
            self._auto_sleep(0.22)
            self._check_interrupt()
        self.controller.mouse_click("right")
        self._auto_sleep(0.12 if not needs_jump else 0.2)
        job["auto_pose"] = {key: round(float(pose[key]), 3) for key in ("x", "y", "z", "yaw", "pitch")}
        job["auto_last_target"] = [int(target[0]), int(target[1]), int(target[2])]
        job["updated_at"] = now_iso()
        self.db.save_job(job)
        self._log(
            f"Auto-build: walked to about X: {pose['x']:.2f}, Z: {pose['z']:.2f}, aimed at X: {target[0]}, Y: {target[1]}, Z: {target[2]} and right-clicked once.",
            level="info",
            category="action",
            project_id=project_id,
            job_id=job_id,
            data={"auto_build": True, "target": list(target), "pose": job["auto_pose"], "stance": list(plan_data["stance"])},
        )

    def _execute_primitives(self, action: ActionProposal, calibration: dict[str, Any]) -> None:
        c = self.controller
        for prim in action_to_primitives(action):
            self._check_interrupt()
            c._run_guard()
            op = prim["op"]
            if op == "observe":
                continue
            if op == "wait":
                deadline = time.monotonic() + float(prim["seconds"])
                while time.monotonic() < deadline:
                    self._check_interrupt()
                    time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
            elif op == "tap":
                c.tap(prim["key"], 1)
            elif op == "tap_many":
                c.tap(prim["key"], count=min(int(prim["count"]), 40), interval=float(prim.get("interval", 0.01)))
            elif op == "write_search":
                c.type_search(prim["text"])
            elif op == "look":
                c.move_rel(int(prim["dx"]), int(prim["dy"]))
            elif op == "hold":
                c.hold_key(prim["key"], int(prim["ms"]), guard=self._input_guard)
            elif op == "click":
                c.mouse_click(prim["button"])
            elif op == "mouse_hold":
                c.mouse_hold(prim["button"], int(prim["ms"]), guard=self._input_guard)
            elif op in ("calibrated_click", "calibrated_move"):
                point = calibration.get(prim["point"])
                if not point:
                    raise HelpPause(f"Creative inventory calibration is missing for '{prim['point']}'.")
                bounds = None
                target = self.capture_target()
                if target is not None and hasattr(self.backend, "window_bounds"):
                    try:
                        bounds = self.backend.window_bounds(int(target["window_id"]))
                    except Exception:
                        bounds = None
                c.move_to_normalized(float(point["x"]), float(point["y"]), bounds=bounds)
                if op == "calibrated_click":
                    c.mouse_click("left")
            elif op == "release_all":
                c.release_all()
            else:
                raise HelpPause(f"Unsupported input primitive '{op}'")

    def _verify(self, action: ActionProposal, before: Image.Image, after: Image.Image, pre_id: str, post_id: str) -> dict[str, Any]:
        t = action.action_type
        ts = now_iso()
        if t in ("place_at_crosshair", "remove_at_crosshair", "mine_at_crosshair"):
            frac = changed_fraction(before, after, box=(0.18, 0.10, 0.82, 0.86), pixel_threshold=22)
            threshold = self.config.verification_diff_threshold
            ok = frac >= threshold
            return {
                "verified": ok,
                "method": "visual_change_at_crosshair",
                "changed_fraction": round(frac, 6),
                "threshold": threshold,
                "pre_screenshot_id": pre_id,
                "post_screenshot_id": post_id,
                "detail": (
                    f"new screenshot shows a visible change near the crosshair ({frac:.3%} of pixels; threshold {threshold:.3%}). "
                    "Block identity is not OCR-confirmed."
                    if ok
                    else f"no visible change near the crosshair ({frac:.3%} of pixels; threshold {threshold:.3%}); the action is NOT assumed complete."
                ),
                "timestamp": ts,
            }
        if t == "creative_select_block":
            frac = changed_fraction(before, after, box=(0.10, 0.86, 0.90, 1.0), pixel_threshold=16)
            threshold = max(0.0005, self.config.verification_diff_threshold * 0.5)
            ok = frac >= threshold
            return {
                "verified": ok,
                "method": "visual_change_in_hotbar_area",
                "changed_fraction": round(frac, 6),
                "threshold": threshold,
                "pre_screenshot_id": pre_id,
                "post_screenshot_id": post_id,
                "detail": (
                    f"hotbar area changed after inventory selection ({frac:.3%} of pixels; threshold {threshold:.3%}). Item identity is inferred from the scripted search; calibrate and check visually."
                    if ok
                    else f"hotbar area did not visibly change ({frac:.3%} of pixels; threshold {threshold:.3%}); selection is NOT verified."
                ),
                "timestamp": ts,
            }
        method = "screenshot_captured" if t in ("observe", "wait") else "input_acknowledged"
        frac = changed_fraction(before, after, box=(0.0, 0.0, 1.0, 1.0), pixel_threshold=22)
        detail = (
            "fresh screenshot captured; no input was sent."
            if t in ("observe", "wait")
            else "bounded input was sent, acknowledged by the controller and all inputs were released. This step does not claim a visual block change."
        )
        return {
            "verified": True,
            "method": method,
            "changed_fraction": round(frac, 6),
            "threshold": None,
            "pre_screenshot_id": pre_id,
            "post_screenshot_id": post_id,
            "detail": detail,
            "timestamp": ts,
        }

    # -------------------------------------------------------------- complete
    def _complete_job(self, job: dict[str, Any], plan: Plan) -> None:
        now = now_iso()
        job["status"] = "completed"
        job["ended_at"] = now
        job["updated_at"] = now
        job["current_task"] = "Completed — all planned steps were executed and verified"
        job["last_verified_action"] = job.get("last_verified_action") or self._last_verified_action
        self.db.save_job(job)
        plan.completed_at = now
        plan.completion_note = f"Job {job['id']} completed: {job.get('verified_actions', 0)} actions verified in this run."
        self._update_phase_statuses(plan)
        plan.updated_at = now
        self.db.save_plan(plan.model_dump())
        with self._lock:
            self.state = "completed"
            self.owner = "user"
            self.pause_reason = ""
            self.pending_approval_id = None
        self.controller.release_all()
        self._log(
            f"Job completed: {plan.title}. {job.get('verified_actions', 0)} actions verified in this run; all planned steps completed.",
            level="success",
            category="progress",
            project_id=plan.project_id,
            job_id=job["id"],
            data={"job_id": job["id"], "verified_actions": job.get("verified_actions", 0)},
        )
        self.hub.publish("plan", {"project_id": plan.project_id, "plan_id": plan.id, "version": plan.version, "reason": "job_complete"})
        self.hub.publish("job", {"project_id": plan.project_id, "job": job})
        self._save_checkpoint(job, plan, screenshot_id=self._last_screenshot_id, last_action=None, verification=job.get("last_verification"))
        self._trigger_suggestion("job_complete", plan.project_id)
        self._publish()

    # ------------------------------------------------------------- checkpoint
    def _build_checkpoint(self, job: dict[str, Any], plan: Plan, *, screenshot_id: str | None, last_action: ActionProposal | None, verification: dict[str, Any] | None) -> Checkpoint:
        exec_steps = self._executable_steps(plan)
        idx = int(job.get("step_index", 0))
        step = exec_steps[idx] if 0 <= idx < len(exec_steps) else None
        phase = self._phase_for_step(plan, step) if step else None
        pending = [
            a for a in self.db.list_approvals(project_id=plan.project_id, status="pending") if a.get("job_id") == job["id"]
        ]
        inv_obs = self.db.latest_inventory_observation(plan.project_id)
        obs = {
            "hotbar": {
                "selected_slot": job.get("verified_hotbar_slot"),
                "selected_item": job.get("verified_hotbar_item"),
                "verification": job.get("hotbar_verification") or "Unknown",
                "note": "Only slots verified by visual change or user attestation are listed. Other slots are Unknown.",
            },
            "inventory": inv_obs["data"] if inv_obs else {"status": "Unknown", "note": "No inventory observation yet. Counts are not invented."},
            "health": {"status": "Unknown", "note": "Not visually confirmed by an approved vision provider in this run."},
            "hunger": {"status": "Unknown", "note": "Not visually confirmed by an approved vision provider in this run."},
            "position": {"status": "Unknown", "note": "Approximate position/orientation is only recorded when visually inferable."},
            "screen_signature": self._last_post_sig or [],
        }
        remaining = [s.id for s in exec_steps[idx:] if s.status != "completed"] + [s.id for s in exec_steps[:idx] if s.status != "completed"]
        completed = [s.id for s in exec_steps if s.status == "completed"]
        return Checkpoint(
            id=new_id("cp"),
            version=1,
            project_id=plan.project_id,
            job_id=job["id"],
            mode=plan.mode,
            phase_id=phase["id"] if phase else job.get("current_phase_id"),
            current_step_id=step.id if step else job.get("current_step_id"),
            current_step_index=idx,
            repeat_index=int(job.get("repeat_index", 0)),
            repeat_total=step.repeat if step else 1,
            completed_step_ids=completed,
            remaining_step_ids=remaining,
            current_task=job.get("current_task", ""),
            last_verified_action=job.get("last_verified_action") or self._last_verified_action,
            last_action=last_action.model_dump() if last_action else None,
            verification=verification,
            screenshot_id=screenshot_id,
            observations=obs,
            safety_state=self.state,
            pending_approvals=[{"id": a["id"], "title": a["title"], "kind": a["kind"], "risk_level": a["risk_level"]} for a in pending],
            timestamp=now_iso(),
        )

    def _save_checkpoint(self, job: dict[str, Any], plan: Plan, *, screenshot_id: str | None = None, last_action: ActionProposal | None = None, verification: dict[str, Any] | None = None, safe: bool = False) -> Checkpoint | None:
        try:
            cp = self._build_checkpoint(job, plan, screenshot_id=screenshot_id, last_action=last_action, verification=verification)
            self.db.add_checkpoint(cp.model_dump())
            self._log(
                f"Checkpoint saved after {cp.last_verified_action or 'state change'} (step {cp.current_step_index + 1}, repeat {cp.repeat_index + 1}/{cp.repeat_total}).",
                level="info",
                category="checkpoint",
                project_id=plan.project_id,
                job_id=job["id"],
                data={"checkpoint_id": cp.id, "screenshot_id": screenshot_id, "step_id": cp.current_step_id},
            )
            self.hub.publish("checkpoint", {"project_id": plan.project_id, "job_id": job["id"], "checkpoint_id": cp.id, "created_at": cp.timestamp})
            return cp
        except Exception as exc:
            self._log(f"Checkpoint save failed: {type(exc).__name__}: {str(exc)[:160]}", level="error", category="error", project_id=plan.project_id, job_id=job["id"])
            if safe:
                return None
            raise HelpPause("Checkpoint could not be saved; paused for safety.") from exc

    def _checkpoint_safe(self) -> Checkpoint | None:
        with self._lock:
            job_id, plan_id, project_id = self.job_id, self.plan_id, self.project_id
        if not job_id or not plan_id:
            return None
        job = self.db.get_job(job_id)
        plan_dict = self.db.get_plan(plan_id)
        if not job or not plan_dict:
            return None
        plan = Plan.model_validate(plan_dict)
        return self._save_checkpoint(job, plan, screenshot_id=self._last_screenshot_id, last_action=None, verification=job.get("last_verification"), safe=True)

    # ------------------------------------------------------------- recovery
    def recovery_info(self, job_id: str) -> dict[str, Any]:
        job = self.db.get_job(job_id)
        if not job:
            raise EngineError("Job not found", status=404, code="not_found")
        cp = self.db.latest_checkpoint(job_id=job_id)
        if not cp:
            raise EngineError("No checkpoint exists for this job.", status=404, code="checkpoint_missing")
        if job["status"] not in ("interrupted", "paused"):
            raise EngineError("This job is not waiting for checkpoint recovery.", status=409, code="not_recoverable")
        fresh_meta = None
        fresh_img = None
        capture_error = None
        try:
            fresh_meta, fresh_img = self._capture(job["project_id"], job_id, "recovery-fresh", log=True)
        except Exception as exc:
            capture_error = str(exc)[:240]
        cp_meta = self.db.get_screenshot(cp["screenshot_id"]) if cp.get("screenshot_id") else None
        diff = None
        if fresh_img is not None and cp_meta:
            try:
                cp_img = Image.open(cp_meta["path"]).convert("RGB")
                diff = round(difference_score(cp_img, fresh_img), 4)
            except Exception:
                diff = None
        cp_plan = self.db.get_plan(job["plan_id"])
        unresolved = []
        if not cp_plan:
            unresolved.append("The plan is missing.")
        elif cp_plan.get("status") != "approved":
            unresolved.append("The plan is no longer approved.")
        elif cp_plan.get("approval_fingerprint") != job.get("plan_fingerprint") and Plan.model_validate(cp_plan).approval_fingerprint() != job.get("plan_fingerprint"):
            unresolved.append("The plan changed after this checkpoint was created.")
        return {
            "job": job,
            "checkpoint": cp,
            "checkpoint_screenshot": {k: v for k, v in cp_meta.items() if k != "path"} if cp_meta else None,
            "fresh_screenshot": fresh_meta,
            "capture_error": capture_error,
            "visual_difference_score": diff,
            "changed": bool(diff is not None and diff > self.config.scene_change_threshold),
            "summary": self._recovery_summary(job, cp_plan, cp),
            "unresolved": unresolved,
            "requires_confirmation": True,
        }

    @staticmethod
    def _recovery_summary(job: dict[str, Any], plan: dict[str, Any] | None, cp: dict[str, Any]) -> list[str]:
        steps = [s for s in (plan or {}).get("steps", []) if s.get("action") is not None]
        idx = cp.get("current_step_index", 0)
        step = steps[idx] if 0 <= idx < len(steps) else None
        return [
            f"Job {job['id']} ({job.get('mode')}) stopped at: {job.get('pause_reason') or job.get('status')}",
            f"Last verified action: {cp.get('last_verified_action') or 'none'}",
            f"Next step: {step['title'] if step else 'finish job'} (repeat {cp.get('repeat_index', 0) + 1}/{step['repeat'] if step else 1})",
            f"Checkpoint time: {cp.get('timestamp')}",
            "Health, hunger, exact inventory and position are Unknown unless recorded by a visual observation.",
            "No input is sent during recovery. Capture a fresh screenshot, verify the world, then explicitly confirm.",
        ]

    def recover_job(self, job_id: str, *, confirm_world: bool, note: str = "") -> dict[str, Any]:
        if not confirm_world:
            raise EngineError("You must confirm that the fresh screenshot shows the correct world and worksite.", status=400, code="confirmation_required")
        info = self.recovery_info(job_id)
        job = info["job"]
        cp = info["checkpoint"]
        if info["unresolved"]:
            raise EngineError("Cannot recover: " + " ".join(info["unresolved"]), status=409, code="recovery_blocked")
        plan_dict = self.db.get_plan(job["plan_id"])
        plan = Plan.model_validate(plan_dict)
        if self._thread is not None and self._thread.is_alive():
            raise EngineError("Another job is active in this controller process. Stop it before recovering this job.", status=409, code="job_active")
        with self._state_lock:
            with self._lock:
                if self.state in ("running", "waiting_approval"):
                    raise EngineError("A job is active. Stop it before recovering a checkpoint.", status=409, code="job_active")
                if self.state == "stopped":
                    raise EngineError("Emergency stop is latched. Reset the stop first.", status=409, code="estop_latched")
            # Align job progress with checkpoint and reset any partially executed iteration.
            idx = int(cp.get("current_step_index", 0))
            exec_steps = self._executable_steps(plan)
            idx = max(0, min(idx, len(exec_steps)))
            completed_ids = set(cp.get("completed_step_ids", []))
            for i, s in enumerate(exec_steps):
                if i < idx or (s.status == "completed" and s.id in completed_ids):
                    s.status = "completed"
                    s.completed_iterations = s.repeat
                elif i == idx and idx < len(exec_steps):
                    s.status = "pending"
                    s.completed_iterations = 0
                else:
                    s.status = "pending"
                    s.completed_iterations = 0
            plan.updated_at = now_iso()
            self._update_phase_statuses(plan)
            self.db.save_plan(plan.model_dump())
            job["status"] = "paused"
            job["step_index"] = idx
            job["current_step_index"] = idx
            job["repeat_index"] = int(cp.get("repeat_index", 0))
            job["pause_reason"] = "Recovered from checkpoint. Review the fresh screenshot, then resume."
            job["recovered_checkpoint_id"] = cp.get("id")
            job["recovered_from_checkpoint"] = False  # explicit recovery confirmation was just recorded
            job["worksite_confirmed"] = True  # recovery confirmation covers the worksite; resume rechecks focus and screen
            job["updated_at"] = now_iso()
            job["current_task"] = cp.get("current_task") or "Recovered from checkpoint"
            self.db.save_job(job)
            fresh = info["fresh_screenshot"]
            self._last_screenshot_id = fresh["id"] if fresh else self._last_screenshot_id
            self._last_screenshot_at = fresh["captured_at"] if fresh else None
            if fresh and not info["capture_error"]:
                try:
                    self._last_post_sig = coarsened_signature(Image.open(self.db.get_screenshot(fresh["id"])["path"]))
                except Exception:
                    self._last_post_sig = None
            else:
                self._last_post_sig = None
            self._pause_sig = list(self._last_post_sig) if self._last_post_sig else None
            with self._lock:
                self._stop_event = threading.Event()
                self._pause_event = threading.Event()
                self._pause_event.set()
                self._wake_event = threading.Event()
                self.state = "paused"
                self.owner = "user"
                self.job_id = job["id"]
                self.project_id = job["project_id"]
                self.plan_id = job["plan_id"]
                self.pause_reason = job["pause_reason"]
                self.stop_reason = ""
                self.pending_approval_id = None
                self._approval_result = None
                self._thread = None
                self._attempts = {}
                self._browser_absent_since = None
                self._selftest_passed = False
        self.controller.set_guard(self._input_guard)
        self._log(
            f"Checkpoint loaded for job {job_id}: {cp.get('last_verified_action') or 'no verified action'} at step {idx + 1}. "
            "World confirmation recorded. Nothing resumed automatically; press Resume to continue.",
            level="warn",
            category="checkpoint",
            project_id=job["project_id"],
            job_id=job_id,
            data={"checkpoint_id": cp["id"], "step_index": idx, "repeat_index": job["repeat_index"], "note": redact(note)[:500]},
        )
        self._publish()
        self.hub.publish("job", {"project_id": job["project_id"], "job": job})
        return job

    # -------------------------------------------------------------- manual
    def _wait_for_manual_focus(self, stop_event: threading.Event) -> bool:
        start = time.monotonic()
        waiting_logged = False
        while True:
            if stop_event.is_set():
                return False
            with self._lock:
                if self.state == "stopped":
                    return False
            focus = self.controller.current_focus()
            if focus.get("is_game"):
                return True
            if time.monotonic() - start > MANUAL_FOCUS_WAIT_SECONDS:
                return False
            if not waiting_logged:
                waiting_logged = True
                self._manual_focus_waiting = True
                self._log(
                    f"Manual movement queued. Switch to Minecraft within {int(MANUAL_FOCUS_WAIT_SECONDS)}s; movement starts only while Minecraft is focused.",
                    level="info",
                    category="input",
                    project_id=self.project_id,
                    data={"manual": True},
                )
                self._publish()
            time.sleep(0.1)

    def _manual_worker(self, kind: str, project_id: str | None, payload: dict[str, Any], stop_event: threading.Event) -> None:
        ok = False
        try:
            with self._lock:
                if self.state == "stopped":
                    raise EmergencyStopTriggered("Emergency stop is latched")
            self.controller.set_guard(self._manual_guard)
            if not self._wait_for_manual_focus(stop_event):
                if not stop_event.is_set():
                    self._log(
                        "Manual movement cancelled: Minecraft did not come to the foreground within 15 seconds. No input was sent.",
                        level="warn",
                        category="input",
                        project_id=project_id,
                        data={"manual": True, "cancelled": "focus_timeout"},
                    )
                return
            with self._lock:
                if self.state == "stopped":
                    raise EmergencyStopTriggered("Emergency stop is latched")
            if kind == "move":
                key = MOVE_KEYS[payload["direction"]]
                self.controller.hold_key(key, int(payload["duration_ms"]), guard=lambda: (self._manual_hold_guard(), self._raise_if_manual_stopped(stop_event)))
                self._log(
                    f"Manual movement: {payload['direction']} for {int(payload['duration_ms'])} ms. Key released.",
                    level="success",
                    category="input",
                    project_id=project_id,
                    data={"manual": True, "direction": payload["direction"], "duration_ms": int(payload["duration_ms"])},
                )
            elif kind == "look":
                self.controller.move_rel(int(payload["dx"]), int(payload["dy"]))
                self._log(
                    f"Manual look: dx={int(payload['dx'])}, dy={int(payload['dy'])}.",
                    level="success",
                    category="input",
                    project_id=project_id,
                    data={"manual": True, "dx": int(payload["dx"]), "dy": int(payload["dy"])},
                )
            ok = True
        except EmergencyStopTriggered:
            self._log("Manual movement cancelled: emergency stop is latched.", level="warn", category="input", project_id=project_id)
        except AutomationPaused:
            self._log("Manual movement stopped; inputs released.", level="info", category="input", project_id=project_id)
        except FocusLostError as exc:
            self._log(f"Manual movement cancelled: {exc}", level="warn", category="input", project_id=project_id)
        except AutomationError as exc:
            self._log(f"Manual movement could not run: {exc}", level="warn", category="input", project_id=project_id)
        except Exception as exc:
            self._log(f"Manual movement error: {type(exc).__name__}: {str(exc)[:160]}", level="error", category="error", project_id=project_id)
        finally:
            try:
                self.controller.release_all()
            except Exception:
                pass
            self._manual_focus_waiting = False
            with self._lock:
                alive = self._worker_alive
            if not alive:
                self.controller.set_guard(self._input_guard)
            self._publish()

    def _raise_if_manual_stopped(self, stop_event: threading.Event) -> None:
        if stop_event.is_set():
            raise AutomationPaused("Manual movement stopped")

    def _begin_manual(self, project_id: str | None) -> tuple[str | None, Mode]:
        """Pause automation if needed, switch ownership to the user, and return (project_id, mode)."""
        with self._lock:
            if self.state == "stopped":
                raise EngineError("Emergency stop is latched. Reset the stop before sending input.", status=409, code="estop_latched")
            job_mode = self.db.get_job(self.job_id)["mode"] if self.job_id and self.db.get_job(self.job_id) else None
        pid = project_id or self.project_id
        project = self.db.get_project(pid) if pid else None
        if not pid or not project:
            raise EngineError("Select a project first so the controller knows Creative or Survival mode.", status=400, code="project_required")
        plan_dict = self.db.get_project_plan(pid)
        mode: Mode = (plan_dict or {}).get("mode") or project["mode"]
        if self.state in ("running", "waiting_approval"):
            self.pause("Manual control taken by user", manual=True)
            if self._thread is not None and self._thread.is_alive() and threading.current_thread() is not self._thread:
                self._thread.join(timeout=2.0)
        else:
            job = self.db.get_job(self.job_id) if self.job_id else None
            if job and job["status"] == "paused":
                job["manual_since_pause"] = True
                job["updated_at"] = now_iso()
                self.db.save_job(job)
        with self._lock:
            self.owner = "user"
        return pid, mode

    def _start_manual_thread(self, kind: str, pid: str, payload: dict[str, Any]) -> None:
        self._manual_stop_event.set()
        prev = self._manual_thread
        self.controller.release_all()
        if prev is not None and prev.is_alive() and prev is not threading.current_thread():
            prev.join(timeout=0.8)
        event = threading.Event()
        self._manual_stop_event = event
        thread = threading.Thread(target=self._manual_worker, args=(kind, pid, payload, event), name="mcb-manual", daemon=True)
        self._manual_thread = thread
        thread.start()

    def manual_move(self, project_id: str | None, direction: str, duration_ms: int = 400) -> dict[str, Any]:
        if direction not in MOVE_KEYS:
            raise EngineError("Unsupported movement direction", status=400, code="bad_direction")
        if not 50 <= int(duration_ms) <= 1200:
            raise EngineError("Manual movement duration must be 50–1200 ms", status=400, code="bad_duration")
        pid, mode = self._begin_manual(project_id)
        if direction in ("ascend", "descend") and mode != "creative":
            raise EngineError(
                "Ascend and descend are Creative flight controls. They are not available in Survival mode.",
                status=400,
                code="flight_unavailable",
            )
        self._log(
            f"Manual control requested: {direction} for {int(duration_ms)} ms. AI automation is paused if it was active.",
            level="info",
            category="input",
            project_id=pid,
            data={"manual": True, "direction": direction, "duration_ms": int(duration_ms)},
        )
        self._start_manual_thread("move", pid, {"direction": direction, "duration_ms": int(duration_ms)})
        self._publish()
        return {"owner": "user", "queued": direction, "duration_ms": int(duration_ms), "mode": mode}

    def manual_look(self, project_id: str | None, dx: int, dy: int) -> dict[str, Any]:
        if not (-300 <= int(dx) <= 300 and -220 <= int(dy) <= 220) or (int(dx) == 0 and int(dy) == 0):
            raise EngineError("Look movement is bounded and must change x or y.", status=400, code="bad_look")
        pid, _mode = self._begin_manual(project_id)
        self._log(f"Manual look requested: dx={int(dx)}, dy={int(dy)}.", level="info", category="input", project_id=pid, data={"manual": True, "dx": int(dx), "dy": int(dy)})
        self._start_manual_thread("look", pid, {"dx": int(dx), "dy": int(dy)})
        self._publish()
        return {"owner": "user", "queued": "look", "dx": int(dx), "dy": int(dy)}

    def manual_stop(self) -> dict[str, Any]:
        self._manual_stop_event.set()
        released = self.controller.release_all()
        self._log("Stop Movement: held inputs released.", level="info", category="input", project_id=self.project_id, data={"manual": True, "released": released})
        self._publish()
        return {"released": released}

    # ---------------------------------------------------------- suggestions
    def _trigger_suggestion(self, trigger: str, project_id: str) -> None:
        hook = self.suggestion_hook
        if hook is None:
            return

        def runner() -> None:
            try:
                hook(project_id, trigger)
            except Exception as exc:
                self._log(f"Suggestion evaluation skipped: {type(exc).__name__}: {str(exc)[:160]}", level="warn", category="suggestion", project_id=project_id, data={"trigger": trigger})

        threading.Thread(target=runner, name="mcb-suggestions", daemon=True).start()

    # ------------------------------------------------------------- shutdown
    def shutdown(self) -> None:
        try:
            if self.state in ("running", "waiting_approval"):
                self.pause("Controller shutting down", manual=False)
            self._manual_stop_event.set()
            self.controller.release_all()
            # The worker may be persisting a safety checkpoint after it publishes
            # the paused state. Do not close SQLite underneath that worker.
            thread = self._thread
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=5.0)
        except Exception:
            pass
