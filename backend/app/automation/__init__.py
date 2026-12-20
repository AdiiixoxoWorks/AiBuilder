"""Bounded visible-GUI automation backends and input controller."""
from .base import (
    AutomationBackend,
    AutomationError,
    AutomationPaused,
    BoundsError,
    EmergencyStopTriggered,
    FailSafeTriggered,
    FocusLostError,
    InputRejected,
    PermissionMissingError,
    ScreenCaptureError,
)
from .controller import InputController

__all__ = [
    "AutomationBackend",
    "AutomationError",
    "AutomationPaused",
    "BoundsError",
    "EmergencyStopTriggered",
    "FailSafeTriggered",
    "FocusLostError",
    "InputRejected",
    "PermissionMissingError",
    "ScreenCaptureError",
    "InputController",
]
