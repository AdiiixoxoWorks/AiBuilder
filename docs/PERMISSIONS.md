# macOS permissions

The real backend uses PyAutoGUI for visible mouse/keyboard input and screenshots, `osascript`/System Events to read the frontmost app, and `pynput` for the global emergency hotkey. macOS requires explicit permissions.

## Required permissions

Grant these to the app that launches the controller (Terminal, iTerm, VS Code, or the Python binary):

1. **Screen Recording** — needed to capture Minecraft screenshots for previews, verification and checkpoints.
   - System Settings → Privacy & Security → Screen & System Audio Recording → enable your terminal/app.
2. **Accessibility** — needed to send mouse clicks and key presses and to read the frontmost application.
   - System Settings → Privacy & Security → Accessibility → enable your terminal/app.
3. **Input Monitoring** — needed for the global emergency hotkey (`Ctrl+Option+Cmd+S` by default).
   - System Settings → Privacy & Security → Input Monitoring → enable your terminal/app.

After changing permissions, quit and reopen the terminal/app, then restart the controller.

## Check permissions in the app

The controller reports permissions in `GET /api/v1/controller/status` (`permissions.screen_recording`, `permissions.accessibility`) and in the **Status & environment** panel. A real job will not start while required permissions are missing.

You can also check from a terminal:

```bash
cd backend
../.venv/bin/python - <<'PY'
from app.automation.macos import _preflight_permissions
print(_preflight_permissions())
PY
```

## PyAutoGUI fail-safe

PyAutoGUI's fail-safe is always enabled. Move the mouse pointer to a screen corner to abort input immediately. The controller catches the fail-safe, releases all inputs and pauses/stops safely.

## Global emergency hotkey

Default: `Ctrl + Option + Cmd + S`. It calls the same emergency stop as the web **STOP** button: releases all inputs, stops the job and latches automation off until you press **Reset stop** in the UI.

Change it with `MCB_HOTKEY` (pynput syntax, e.g. `<ctrl>+<alt>+s`). If the hotkey cannot be armed (for example Input Monitoring is missing), the controller logs a warning and the web Stop button, chat "stop" and PyAutoGUI fail-safe remain available.

## Focus requirement

Minecraft must be the frontmost app for any input. The controller waits up to 20 seconds for focus before a job step and 15 seconds for manual movement, showing a focus prompt in the UI. If Minecraft loses focus during input, inputs are released and the job pauses.

Because the browser and Minecraft cannot both be foreground, the UI prompts you to switch to Minecraft before approvals and input. The browser reconnects automatically when you switch back.

## Minecraft window name

By default the controller treats a frontmost app named `Minecraft`, `Blockintosh` or `wine` as the game. `Blockintosh` and `wine` cover Minecraft Bedrock running through Blockintosh on macOS. If your launcher/window reports a different app name, set `MCB_GAME_APP_NAMES` (comma-separated).

Blockintosh Bedrock uses a Wine window. Focus detection and visible input are expected to work the same way, but real input with Blockintosh has not been verified yet. Bedrock's Creative inventory layout may differ from Java; recalibrate the two inventory points from a real screenshot and test one placement first.
