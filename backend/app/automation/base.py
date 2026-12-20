"""GUI backend interface and errors. Backends only see bounded low-level input calls."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable

from PIL import Image


class AutomationError(Exception):
    code = "automation_error"


class ScreenCaptureError(AutomationError):
    code = "screen_capture_failed"


class PermissionMissingError(AutomationError):
    code = "permission_missing"


class FocusLostError(AutomationError):
    code = "focus_lost"


class FailSafeTriggered(AutomationError):
    code = "failsafe_triggered"


class InputRejected(AutomationError):
    code = "input_rejected"


class BoundsError(InputRejected):
    code = "pointer_bounds"


class AutomationPaused(AutomationError):
    code = "paused"


class EmergencyStopTriggered(AutomationError):
    code = "stopped"


FOCUS_WAIT_HINT = (
    "Click Start or Approve, then switch to Minecraft (for example with Cmd+Tab) within 20 seconds. "
    "Input is sent only while Minecraft is the foreground application."
)


class AutomationBackend(ABC):
    """Low-level visible GUI operations. No Minecraft internals are available here."""

    name: str = "unknown"
    simulated: bool = False
    label: str = "Unknown backend"

    def set_failsafe_callback(self, callback: Callable[[], None] | None) -> None:
        self._failsafe_callback = callback

    def trigger_failsafe(self) -> None:
        cb = getattr(self, "_failsafe_callback", None)
        if cb:
            cb()

    @abstractmethod
    def capture(self) -> Image.Image: ...

    @abstractmethod
    def size(self) -> tuple[int, int]: ...

    @abstractmethod
    def position(self) -> tuple[int, int]: ...

    @abstractmethod
    def move_to(self, x: int, y: int) -> None: ...

    @abstractmethod
    def move_rel(self, dx: int, dy: int) -> None: ...

    @abstractmethod
    def mouse_down(self, button: str) -> None: ...

    @abstractmethod
    def mouse_up(self, button: str) -> None: ...

    @abstractmethod
    def key_down(self, key: str) -> None: ...

    @abstractmethod
    def key_up(self, key: str) -> None: ...

    @abstractmethod
    def type_text(self, text: str) -> None: ...

    @abstractmethod
    def frontmost_app(self) -> dict[str, Any]: ...

    def permissions(self) -> dict[str, Any]:
        return {"screen_recording": True, "accessibility": True, "platform": "unknown", "supported": True}

    def describe(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "simulated": self.simulated}
