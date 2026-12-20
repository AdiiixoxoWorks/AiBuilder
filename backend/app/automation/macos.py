"""macOS visible-GUI backend built on PyAutoGUI, Pillow and read-only Cocoa queries."""
from __future__ import annotations

import ctypes
import sys
import time
from typing import Any, Callable

from PIL import Image

from .base import (
    AutomationBackend,
    BoundsError,
    FailSafeTriggered,
    InputRejected,
    PermissionMissingError,
    ScreenCaptureError,
)

MAC_KEY_NAMES = {
    "esc": "esc",
    "space": "space",
    "shift": "shift",
    "backspace": "backspace",
    "e": "e",
    "w": "w",
    "a": "a",
    "s": "s",
    "d": "d",
    "1": "1",
    "2": "2",
    "3": "3",
    "4": "4",
    "5": "5",
    "6": "6",
    "7": "7",
    "8": "8",
    "9": "9",
}


def _preflight_permissions() -> dict[str, Any]:
    screen = False
    accessibility = False
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        screen = bool(cg.CGPreflightScreenCaptureAccess())
    except Exception:
        screen = False
    try:
        ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        ax.AXIsProcessTrusted.restype = ctypes.c_bool
        accessibility = bool(ax.AXIsProcessTrusted())
    except Exception:
        accessibility = False
    return {
        "screen_recording": screen,
        "accessibility": accessibility,
        "platform": sys.platform,
        "supported": sys.platform == "darwin",
    }


class MacOSBackend(AutomationBackend):
    name = "macos"
    simulated = False
    label = "macOS PyAutoGUI backend (real visible screen input)"

    def __init__(self, fail_safe_callback: Callable[[], None] | None = None) -> None:
        self._failsafe_callback = fail_safe_callback
        self._pyautogui = None
        self._load_error: str | None = None
        self._import_backend()

    def _import_backend(self) -> None:
        if sys.platform != "darwin":
            self._load_error = "The real GUI backend is supported on macOS only. Use the simulated backend for tests."
            return
        try:
            import pyautogui  # type: ignore

            pyautogui.FAILSAFE = True  # Never disable. A screen-corner pointer triggers it.
            pyautogui.PAUSE = 0.015
            self._pyautogui = pyautogui
        except Exception as exc:
            self._load_error = f"PyAutoGUI could not start: {type(exc).__name__}: {str(exc)[:160]}"

    def _pg(self):
        if self._pyautogui is None:
            raise PermissionMissingError(self._load_error or "PyAutoGUI is not available on this system")
        return self._pyautogui

    def _call(self, fn, *args, **kwargs):
        """Run a PyAutoGUI call and turn its fail-safe into a controller emergency stop."""
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            name = type(exc).__name__
            if "FailSafe" in name:
                if self._failsafe_callback:
                    self._failsafe_callback()
                raise FailSafeTriggered("PyAutoGUI fail-safe triggered: the pointer reached a screen corner.") from exc
            raise

    def permissions(self) -> dict[str, Any]:
        perms = _preflight_permissions()
        if self._load_error:
            perms["load_error"] = self._load_error
        return perms

    def capture(self) -> Image.Image:
        pg = self._pg()
        perms = self.permissions()
        if not perms.get("screen_recording"):
            raise PermissionMissingError(
                "Screen Recording permission is missing. Open System Settings → Privacy & Security → Screen & System Audio Recording, "
                "enable the Terminal (or the launcher) that starts this controller, then restart the controller."
            )
        try:
            img = self._call(pg.screenshot)
        except FailSafeTriggered:
            raise
        except Exception as exc:
            raise ScreenCaptureError(f"Could not capture the screen: {type(exc).__name__}: {str(exc)[:160]}") from exc
        if img is None or getattr(img, "width", 0) < 16:
            raise ScreenCaptureError("The screenshot was empty. Check Screen Recording permission for this process.")
        return img.convert("RGB")

    def size(self) -> tuple[int, int]:
        try:
            w, h = self._pg().size()
            return int(w), int(h)
        except PermissionMissingError:
            raise
        except Exception as exc:
            raise PermissionMissingError(f"Could not read screen size: {exc}") from exc

    def position(self) -> tuple[int, int]:
        try:
            x, y = self._pg().position()
            return int(x), int(y)
        except PermissionMissingError:
            raise
        except Exception as exc:
            raise PermissionMissingError(f"Could not read pointer position (Accessibility permission?): {exc}") from exc

    def move_to(self, x: int, y: int) -> None:
        w, h = self.size()
        if not (0 <= x < w and 0 <= y < h):
            raise BoundsError("Pointer target is outside the screen")
        self._call(self._pg().moveTo, x, y, duration=0.0)

    def move_rel(self, dx: int, dy: int) -> None:
        # PyAutoGUI's fail-safe checks the target point, so callers keep the pointer away from corners.
        self._call(self._pg().moveRel, dx, dy, duration=0.0)

    def mouse_down(self, button: str) -> None:
        if button not in ("left", "right", "middle"):
            raise InputRejected("Unsupported mouse button")
        self._call(self._pg().mouseDown, button=button)

    def mouse_up(self, button: str) -> None:
        if button not in ("left", "right", "middle"):
            raise InputRejected("Unsupported mouse button")
        self._call(self._pg().mouseUp, button=button)

    def key_down(self, key: str) -> None:
        name = MAC_KEY_NAMES.get(key)
        if not name:
            raise InputRejected(f"Key '{key}' is not allowlisted for game control")
        self._call(self._pg().keyDown, name)

    def key_up(self, key: str) -> None:
        name = MAC_KEY_NAMES.get(key)
        if not name:
            raise InputRejected(f"Key '{key}' is not allowlisted for game control")
        self._call(self._pg().keyUp, name)

    def type_text(self, text: str) -> None:
        # Only the controller's creative-inventory search passes allowlisted lowercase text here.
        self._call(self._pg().write, text, interval=0.02)

    def frontmost_app(self) -> dict[str, Any]:
        try:
            from AppKit import NSWorkspace  # type: ignore

            app = NSWorkspace.sharedWorkspace().frontmostApplication()
            if app is None:
                return {"name": "Unknown", "bundle_id": "", "pid": None}
            name = str(app.localizedName() or "")
            bundle = str(app.bundleIdentifier() or "")
            return {"name": name, "bundle_id": bundle, "pid": int(app.processIdentifier())}
        except Exception:
            # Read-only fallback using System Events.
            try:
                import subprocess

                out = subprocess.run(
                    ["osascript", "-e", 'tell application "System Events" to get name of first application process whose frontmost is true'],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                name = out.stdout.strip() or "Unknown"
                return {"name": name, "bundle_id": "", "pid": None}
            except Exception:
                return {"name": "Unknown", "bundle_id": "", "pid": None}

    def describe(self) -> dict[str, Any]:
        return {**super().describe(), "load_error": self._load_error}
