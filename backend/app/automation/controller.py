"""InputController: every synthetic input goes through here. It tracks and releases held inputs."""
from __future__ import annotations

import re
import threading
import time
from typing import Any, Callable

from ..safety import ALLOWED_GAME_KEYS
from .base import (
    AutomationBackend,
    AutomationError,
    AutomationPaused,
    BoundsError,
    EmergencyStopTriggered,
    FocusLostError,
    InputRejected,
    PermissionMissingError,
)

INTERNAL_CONTROL_KEYS = ALLOWED_GAME_KEYS | {"backspace"}
SEARCH_TEXT = re.compile(r"^[a-z0-9 _\-]{1,40}$")
BUTTONS = {"left", "right"}
SLICE_SECONDS = 0.03


class InputController:
    """Serializes all GUI input, enforces focus, bounds and releases every held input."""

    def __init__(self, backend: AutomationBackend, config, *, guard: Callable[[], None] | None = None, logger: Callable[..., Any] | None = None):
        self.backend = backend
        self.config = config
        self._guard = guard
        self._log = logger
        self._lock = threading.RLock()
        self.held_keys: set[str] = set()
        self.held_buttons: set[str] = set()
        self._event = threading.Event()  # wakes sleeps on release_all
        self.last_focus: dict[str, Any] | None = None
        self.total_key_presses = 0
        self.total_clicks = 0

    def set_guard(self, guard: Callable[[], None] | None) -> None:
        self._guard = guard

    def set_logger(self, logger: Callable[..., Any] | None) -> None:
        self._log = logger

    def _run_guard(self) -> None:
        if self._guard is not None:
            self._guard()

    def is_game_app(self, app: dict[str, Any]) -> bool:
        # If user explicitly selected a game app, use that instead of auto-detection.
        selected = getattr(self.config, "selected_game_app", None)
        if selected:
            name = str(app.get("name") or "").lower()
            bundle = str(app.get("bundle_id") or "").lower()
            s = selected.strip().lower()
            if s and (s == name or s in name or s in bundle):
                return True
        # Fall back to auto-detection.
        name = str(app.get("name") or "").lower()
        bundle = str(app.get("bundle_id") or "").lower()
        target = " ".join(str(t) for t in getattr(self.config, "game_app_names", ("Minecraft",))).lower()
        targets = [t.strip().lower() for t in getattr(self.config, "game_app_names", ("Minecraft",))]
        for t in targets:
            if t and (t == name or t in name or t in bundle):
                return True
        return name == "minecraft" or "minecraft" in bundle

    def current_focus(self) -> dict[str, Any]:
        try:
            app = self.backend.frontmost_app()
        except Exception as exc:
            app = {"name": "Unknown", "bundle_id": "", "error": type(exc).__name__}
        app = dict(app)
        app["is_game"] = bool(app.get("is_game")) if self.backend.simulated else self.is_game_app(app)
        self.last_focus = app
        return app

    def _ensure_ready_for_input(self) -> None:
        """Called while holding the controller lock, before any new press/click/move."""
        self._run_guard()
        app = self.current_focus()
        if not app.get("is_game"):
            raise FocusLostError(
                f"Focus is on '{app.get('name', 'Unknown')}', not Minecraft. Automation stopped sending input."
            )

    def _sleep(self, seconds: float) -> None:
        self._event.wait(timeout=max(0.0, seconds))

    def _unlockable_sleep(self, seconds: float) -> None:
        # Do not hold the controller lock during sleeps, so release_all can run from another thread.
        self._event.wait(timeout=max(0.0, seconds))

    # ---- keyboard ----------------------------------------------------------
    def tap(self, key: str, count: int = 1, interval: float = 0.02) -> None:
        if key not in INTERNAL_CONTROL_KEYS:
            raise InputRejected(f"Key '{key}' is not allowlisted")
        count = max(1, min(int(count), 40))
        for i in range(count):
            self.key_down(key)
            try:
                self._unlockable_sleep(0.03)
            finally:
                self.key_up(key)
            if i < count - 1:
                self._unlockable_sleep(max(0.0, min(interval, 0.2)))

    def key_down(self, key: str) -> None:
        if key not in INTERNAL_CONTROL_KEYS:
            raise InputRejected(f"Key '{key}' is not allowlisted")
        with self._lock:
            self._ensure_ready_for_input()
            self.backend.key_down(key)
            self.held_keys.add(key)
            self.total_key_presses += 1

    def key_up(self, key: str) -> None:
        """Releases are always attempted, even if focus changed or the controller is stopping."""
        with self._lock:
            self.held_keys.discard(key)
            if key not in INTERNAL_CONTROL_KEYS:
                raise InputRejected(f"Key '{key}' is not allowlisted")
            try:
                self.backend.key_up(key)
            except Exception:
                pass

    def hold_key(self, key: str, duration_ms: int, *, guard: Callable[[], None] | None = None) -> None:
        if key not in ALLOWED_GAME_KEYS:
            raise InputRejected(f"Key '{key}' cannot be held for movement")
        duration_ms = int(duration_ms)
        if not 1 <= duration_ms <= 1500:
            raise InputRejected("Hold duration must be between 1 and 1500 ms")
        deadline = time.monotonic() + duration_ms / 1000.0
        self.key_down(key)
        try:
            while True:
                if guard is not None:
                    guard()
                self._sleep(SLICE_SECONDS)
                # Focus must stay on Minecraft for the whole hold.
                self._ensure_ready_for_input()
                if time.monotonic() >= deadline:
                    break
        finally:
            self.key_up(key)

    # ---- mouse -------------------------------------------------------------
    def mouse_click(self, button: str) -> None:
        self.mouse_down(button)
        try:
            self._unlockable_sleep(0.045)
        finally:
            self.mouse_up(button)

    def mouse_down(self, button: str) -> None:
        if button not in BUTTONS:
            raise InputRejected("Only left and right mouse buttons are allowed")
        with self._lock:
            self._ensure_ready_for_input()
            self.backend.mouse_down(button)
            self.held_buttons.add(button)
            self.total_clicks += 1

    def mouse_up(self, button: str) -> None:
        with self._lock:
            self.held_buttons.discard(button)
            if button not in BUTTONS:
                raise InputRejected("Only left and right mouse buttons are allowed")
            try:
                self.backend.mouse_up(button)
            except Exception:
                pass

    def mouse_hold(self, button: str, duration_ms: int, *, guard: Callable[[], None] | None = None) -> None:
        if button not in BUTTONS:
            raise InputRejected("Only left and right mouse buttons are allowed")
        duration_ms = int(duration_ms)
        if not 1 <= duration_ms <= 1500:
            raise InputRejected("Mouse hold must be between 1 and 1500 ms")
        deadline = time.monotonic() + duration_ms / 1000.0
        self.mouse_down(button)
        try:
            while True:
                if guard is not None:
                    guard()
                self._sleep(SLICE_SECONDS)
                self._ensure_ready_for_input()
                if time.monotonic() >= deadline:
                    break
        finally:
            self.mouse_up(button)

    def _require_focus_only(self) -> None:
        self._run_guard()
        app = self.current_focus()
        if not app.get("is_game"):
            raise FocusLostError(f"Focus is on '{app.get('name', 'Unknown')}', not Minecraft.")

    def _safe_bounds(self) -> tuple[int, int]:
        w, h = self.backend.size()
        if w < 8 or h < 8:
            raise BoundsError("Screen size is unavailable")
        return int(w), int(h)

    def move_rel(self, dx: int, dy: int) -> tuple[int, int]:
        dx, dy = int(dx), int(dy)
        if not (-300 <= dx <= 300 and -220 <= dy <= 220):
            raise BoundsError("Relative pointer movement is bounded to |dx| <= 300 and |dy| <= 220")
        with self._lock:
            self._ensure_ready_for_input()
            w, h = self._safe_bounds()
            x, y = self.backend.position()
            nx, ny = x + dx, y + dy
            # Keep away from all four corners: PyAutoGUI's fail-safe reserves those points.
            if not (2 <= nx <= w - 3 and 2 <= ny <= h - 3):
                raise BoundsError("Relative pointer movement would leave the safe screen area")
            self.backend.move_rel(dx, dy)
            return dx, dy

    def move_to_normalized(self, nx: float, ny: float, bounds: dict[str, int] | None = None) -> None:
        nx, ny = float(nx), float(ny)
        if not (0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0):
            raise BoundsError("Calibration point must be normalized between 0 and 1")
        with self._lock:
            self._ensure_ready_for_input()
            if bounds:
                # Map a point on the captured window screenshot to global desktop coordinates.
                bx, by = int(bounds["x"]), int(bounds["y"])
                bw, bh = int(bounds["width"]), int(bounds["height"])
                if bw < 8 or bh < 8:
                    raise BoundsError("Selected capture window is too small")
                tx = min(bx + bw - 3, max(bx + 2, int(round(bx + nx * bw))))
                ty = min(by + bh - 3, max(by + 2, int(round(by + ny * bh))))
            else:
                w, h = self._safe_bounds()
                tx = min(w - 3, max(2, int(round(nx * w))))
                ty = min(h - 3, max(2, int(round(ny * h))))
            self.backend.move_to(tx, ty)

    def type_search(self, text: str) -> None:
        if not SEARCH_TEXT.match(text or ""):
            raise InputRejected("Search text contains unsupported characters")
        with self._lock:
            self._ensure_ready_for_input()
            self.backend.type_text(text)

    # ---- release guarantees ------------------------------------------------
    def release_all(self) -> dict[str, list[str]]:
        """Release every tracked key and mouse button. Safe to call from any thread."""
        self._event.set()
        with self._lock:
            keys = list(self.held_keys)
            buttons = list(self.held_buttons)
            self.held_keys.clear()
            self.held_buttons.clear()
            for key in keys:
                try:
                    self.backend.key_up(key)
                except Exception:
                    pass
            for btn in buttons:
                try:
                    self.backend.mouse_up(btn)
                except Exception:
                    pass
            self._event.clear()
            return {"keys": keys, "buttons": buttons}

    def held_snapshot(self) -> dict[str, list[str]]:
        with self._lock:
            return {"keys": sorted(self.held_keys), "buttons": sorted(self.held_buttons)}

    def permissions(self) -> dict[str, Any]:
        try:
            return self.backend.permissions()
        except Exception as exc:
            return {"screen_recording": False, "accessibility": False, "supported": False, "error": str(exc)[:160]}

    def self_test_release(self) -> dict[str, Any]:
        """Emergency-release self-test: briefly hold Shift (sneak), then release through the stop path."""
        self.key_down("shift")
        try:
            self._unlockable_sleep(0.06)
        finally:
            released = self.release_all()
        snap = self.held_snapshot()
        ok = "shift" in released["keys"] and not snap["keys"] and not snap["buttons"]
        if not ok:
            raise AutomationError("Emergency release self-test failed: an input remained tracked")
        return {"ok": ok, "released": released["keys"], "held_after": snap}
