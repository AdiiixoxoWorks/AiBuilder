"""Optional global emergency-stop hotkey. It only calls the supplied callback."""
from __future__ import annotations

import threading
from typing import Callable


class GlobalHotkeyListener:
    def __init__(self, hotkey: str, callback: Callable[[], None]):
        self.hotkey = hotkey
        self.callback = callback
        self._listener = None
        self.available = False
        self.error = ""

    def start(self) -> bool:
        try:
            from pynput import keyboard  # type: ignore

            self._listener = keyboard.GlobalHotKeys({self.hotkey: self._on_activate})
            self._listener.daemon = True
            self._listener.start()
            self.available = True
        except Exception as exc:
            self.available = False
            self.error = f"{type(exc).__name__}: {str(exc)[:140]}"
        return self.available

    def _on_activate(self) -> None:
        # Never raise inside the listener thread. The callback is the controller's emergency stop.
        try:
            self.callback()
        except Exception:
            pass

    def stop(self) -> None:
        try:
            if self._listener is not None:
                self._listener.stop()
        except Exception:
            pass
        self.available = False

    @staticmethod
    def display_name(hotkey: str) -> str:
        return (
            hotkey.replace("<ctrl>", "Ctrl")
            .replace("<alt>", "Option")
            .replace("<cmd>", "Cmd")
            .replace("<shift>", "Shift")
            .replace("+", " + ")
        )
