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

    @staticmethod
    def list_capture_windows(game_app_names: tuple[str, ...] = ("Minecraft", "Blockintosh", "wine")) -> list[dict[str, Any]]:
        """List visible normal application windows that can be captured directly."""
        try:
            import Quartz

            wins = Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
                Quartz.kCGNullWindowID,
            ) or []
        except Exception:
            return []
        games = [str(g).strip().lower() for g in game_app_names if str(g).strip()]
        out: list[dict[str, Any]] = []
        for w in wins:
            try:
                layer = int(w.get("kCGWindowLayer") or 0)
                alpha = float(w.get("kCGWindowAlpha") or 0)
                b = w.get("kCGWindowBounds") or {}
                x, y = int(round(b.get("X", 0))), int(round(b.get("Y", 0)))
                width, height = int(round(b.get("Width", 0))), int(round(b.get("Height", 0)))
            except Exception:
                continue
            if layer != 0 or alpha <= 0 or width < 200 or height < 150:
                continue
            app = str(w.get("kCGWindowOwnerName") or "")
            title = str(w.get("kCGWindowName") or "")
            if not app:
                continue
            out.append({
                "window_id": int(w.get("kCGWindowNumber") or 0),
                "app": app,
                "title": title,
                "pid": int(w.get("kCGWindowOwnerPID") or 0) or None,
                "x": x, "y": y, "width": width, "height": height,
            })
        out.sort(key=lambda item: (
            0 if any(g in item["app"].lower() for g in games) else 1,
            -(int(item["width"]) * int(item["height"])),
        ))
        return out[:40]

    def window_bounds(self, window_id: int) -> dict[str, int] | None:
        for w in self.list_capture_windows():
            if int(w["window_id"]) == int(window_id):
                return {k: int(w[k]) for k in ("x", "y", "width", "height")}
        return None

    def capture_window(self, window_id: int) -> Image.Image:
        """Capture one selected window directly, even when it is not frontmost."""
        perms = self.permissions()
        if not perms.get("screen_recording"):
            raise PermissionMissingError(
                "Screen Recording permission is missing. Open System Settings → Privacy & Security → Screen & System Audio Recording, "
                "enable the Terminal (or the launcher) that starts this controller, then restart the controller."
            )
        try:
            import os
            import subprocess
            import tempfile

            fd, path = tempfile.mkstemp(prefix="mcb-window-", suffix=".png")
            os.close(fd)
            try:
                proc = subprocess.run(
                    ["/usr/sbin/screencapture", "-x", "-o", "-l", str(int(window_id)), path],
                    capture_output=True, text=True, timeout=10,
                )
                if proc.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) == 0:
                    detail = (proc.stderr or "empty image").strip()[:160]
                    raise ScreenCaptureError(f"Could not capture the selected window (id {window_id}): {detail}")
                with Image.open(path) as raw:
                    img = raw.convert("RGB")
                    img.load()
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            if img.width < 16 or img.height < 16:
                raise ScreenCaptureError("The selected window screenshot was empty.")
            return img
        except ScreenCaptureError:
            raise
        except Exception as exc:
            raise ScreenCaptureError(f"Could not capture the selected window: {type(exc).__name__}: {str(exc)[:160]}") from exc

    @staticmethod
    def _virtual_screen_rect() -> tuple[int, int, int, int] | None:
        try:
            import Quartz

            _err, displays, _count = Quartz.CGGetActiveDisplayList(16, None, None)
            rects = []
            for display in displays:
                b = Quartz.CGDisplayBounds(display)
                rects.append((int(b.origin.x), int(b.origin.y), int(b.origin.x + b.size.width), int(b.origin.y + b.size.height)))
            if not rects:
                return None
            return min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects)
        except Exception:
            return None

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
        rect = self._virtual_screen_rect()
        if rect is not None:
            min_x, min_y, max_x, max_y = rect
            if not (min_x <= x < max_x and min_y <= y < max_y):
                raise BoundsError("Pointer target is outside all displays")
        else:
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

    @staticmethod
    def _frontmost_via_lsappinfo() -> dict[str, Any] | None:
        """Ask LaunchServices for a fresh frontmost app.

        NSWorkspace.frontmostApplication() can stay stale inside a long-running
        server process (for example after the game was launched later). A fresh
        lsappinfo query reports the current app on every call.
        """
        try:
            import re
            import subprocess

            front = subprocess.run(
                ["/usr/bin/lsappinfo", "front"],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            asn = front.stdout.strip().splitlines()[0].strip() if front.stdout.strip() else ""
            if not asn.startswith("ASN:"):
                return None
            info = subprocess.run(
                ["/usr/bin/lsappinfo", "info", asn],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            text = info.stdout or ""
            name_match = re.search(r'^"((?:[^"\\]|\\.)*)"', text)
            if not name_match:
                return None
            name = name_match.group(1).replace('\\"', '"')
            bundle_match = re.search(r"bundleID=(.*)", text)
            bundle = bundle_match.group(1).strip().strip('"') if bundle_match else ""
            if bundle in ("[ NULL ]", "NULL"):
                bundle = ""
            pid_match = re.search(r"\bpid = (\d+)", text)
            return {
                "name": name,
                "bundle_id": bundle,
                "pid": int(pid_match.group(1)) if pid_match else None,
            }
        except Exception:
            return None

    def frontmost_app(self) -> dict[str, Any]:
        # Prefer a fresh LaunchServices query so a long-running controller sees
        # apps that were opened or switched to after server startup.
        fresh = self._frontmost_via_lsappinfo()
        if fresh is not None:
            return fresh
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
