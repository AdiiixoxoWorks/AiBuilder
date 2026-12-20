# Troubleshooting

## The page shows "The web frontend has not been built yet"

Build the frontend, then restart the controller:

```bash
cd frontend && npm install --no-audit --no-fund && npm run build
```

## I lost the pairing code

Read `<data_dir>/pairing_code.txt` (default `~/Library/Application Support/MinecraftBuilderAI/pairing_code.txt`) or restart the controller to print it. If you are locked out by rate limiting, wait five minutes. To reset sessions, stop the controller and delete `mcb.sqlite3` in the data folder (this also deletes projects and logs).

## "Not paired" / 401 after restarting the controller

Sessions are stored in SQLite and survive restarts, but deleting the data folder or unpairing revokes them. Pair again with the current code.

## "Missing or invalid CSRF token" (403)

Reload the page so the frontend fetches a fresh CSRF token from `/api/v1/session`. If the session expired (24 h), pair again.

## Real backend will not start a job

Check the **Status & environment** panel and `GET /api/v1/controller/status`:

- **Permissions missing**: grant Screen Recording and Accessibility (and Input Monitoring for the hotkey), then restart the terminal/app and controller. See [PERMISSIONS.md](PERMISSIONS.md).
- **Calibration missing**: open **Calibrate** and mark both Creative inventory points.
- **Emergency stop latched**: press **Reset stop** in the control rail. Reset never resumes a job; start again explicitly.
- **Minecraft not focused**: switch to the Minecraft window within 20 seconds of the prompt.
- **Plan not approved / mode mismatch**: approve the current plan version; changing the project mode after approval requires regenerating the plan.
- **Survival materials not ready**: confirm all finish lines in the Materials tab and press **Ready to Build**.

## Job paused unexpectedly

Common reasons shown in the pause reason and logs:

- **Browser live connection was absent** — the WebSocket disconnected longer than the grace period. Reconnect the browser tab, then press Resume and confirm.
- **Focus lost** — Minecraft was not frontmost. Return to Minecraft and resume.
- **Manual control** — manual movement pauses automated input; a fresh screenshot is required before AI control resumes.
- **Verification failed** — the before/after screenshots did not show the expected change. The engine retries at most twice with fresh approval, then pauses.

## Emergency stop hotkey does nothing

Input Monitoring permission is missing, or another app owns the shortcut. Check the controller log for the hotkey status, grant Input Monitoring, or change `MCB_HOTKEY`. The web STOP button, chat "stop" and PyAutoGUI fail-safe still work.

## PyAutoGUI fail-safe triggered

The mouse pointer moved to a screen corner. Move it back toward the center, check the job state, and resume or restart explicitly.

## Creative block selection fails

Recalibrate the search box and first-result points for the current window size, resolution and GUI scale. Make sure the Creative inventory opens with `E` and the search box is at the calibrated position.

## AI provider errors

- **Freebuff**: confirm `FREEBUFF_API_KEY` is set or saved in the Keychain, check your key's allowance, and press **Test provider**. Freebuff is text-only here; it will not analyze images.
- **Ollama**: confirm `ollama serve` is running on `127.0.0.1:11434` and the model is pulled (`ollama pull qwen2.5vl:7b`).
- **Custom OpenAI-compatible**: check base URL, model and key. External image sharing must be enabled for vision requests.
- Provider failures never switch providers automatically and never send input.

## Voice does not work

Use Chrome or Edge for speech recognition. Check microphone permission for the browser, select the correct language in Voice Settings, and check the Voice tab status. Typed chat always works. "Stop speaking" only stops audio; it does not stop automation.

## Screenshots are not updating

Screenshots are captured on demand and during jobs. In fake mode they are watermarked simulated images. In real mode, Screen Recording permission is required. The preview notes when a screenshot is older than 45 seconds.

## Port already in use

Stop the other process on port 8765 or start with `MCB_PORT=8766` (the allowed origins follow the configured port). Update the URL you open accordingly.

## Data location and reset

Default data folder: `~/Library/Application Support/MinecraftBuilderAI`. Stop the controller before deleting it. API keys in the Keychain (service `MinecraftBuilderAI`) are separate.
