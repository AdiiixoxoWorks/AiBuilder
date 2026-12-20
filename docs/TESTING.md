# Testing & test report

Date: 2026-12-17. Environment: macOS 27.0 (arm64), Python 3.12.16, Node 24.22.1, npm 11.19.1.

## Automated backend tests

Command:

```bash
cd backend && ../.venv/bin/python -m pytest tests -q
```

Result: **54 passed, 0 failed** (warnings only: Starlette TestClient httpx deprecation and Pillow `getdata` deprecation).

All tests use the watermarked `FakeBackend` and temporary data folders. No real mouse/keyboard input is sent and no external service is called.

| File | Tests | Coverage |
| --- | --- | --- |
| `tests/test_safety.py` | 12 | Guided placement approval/attestation, hotbar attestation, disallowed action types, extra parameters, verification requirement, low confidence, Creative calibration requirement, bad search text, Survival flight/creative-inventory rejection, removal approval/attestation, look/wait/move bounds, malformed proposals |
| `tests/test_auth.py` | 11 | Public health, unauthenticated 401s, wrong pairing code, bad Origin, pairing rotation, CSRF enforcement, bad Origin with CSRF, WebSocket 4401/4403, authorized WS hello/ping-pong, unpair revocation, pairing rate limit, security headers and HTML CSP |
| `tests/test_planner.py` | 7 | Plan structure, approval fingerprint stability across progress and invalidation on design change, edit resets approval, geometry patch rebuilds steps/materials, revision creates new version, ledger uses confirmed counts not AI estimates, material substitute resets approval, missing project/plan errors |
| `tests/test_job_flow.py` | 4 | Full Creative job completion with worksite + placement approvals and checkpoints/log export, pause/resume/emergency stop/reset, browser-disconnect pause, recovery after controller restart (never auto-resumes) |
| `tests/test_survival.py` | 4 | Readiness requires confirmed finish lines, gathering approval requires attestation, Survival job blocked until ready, Creative rejects gathering/ready |
| `tests/test_chat_security.py` | 8 | Chat cannot approve plan, low-confidence voice clarification, chat "stop" latches emergency stop, "stop speaking" is audio-only, materials/revision chat, provider API key never returned/logged/exported, log redaction, settings validation and calibration bounds |
| `tests/test_nvidia_provider.py` | 8 | NVIDIA NIM defaults/headers, missing key reported without network, text-only image rejection, external image consent block, request body omits `response_format` and sends images only when allowed, catalog/settings API, API key stored but never returned/logged, provider test without key does not call network |

## Frontend build

Command:

```bash
cd frontend && npm run build
```

Result: **passed** — `tsc --noEmit` clean, Vite production build produced `frontend/dist` (JS ~423 kB, CSS ~42 kB).

## Browser verification (FakeBackend)

The built UI was served by the controller in fake mode (`MCB_BACKEND=fake`, temporary data folder) and checked in the local Chromium browser:

- Pairing screen rendered; pairing with the code from `pairing_code.txt` succeeded and loaded the dashboard.
- Dashboard, New Build, Projects, Saved Plans, Active Jobs, Build History, AI Providers, Voice Settings, Logs & Checkpoints, Settings and Dashboard navigation all rendered without console errors after fixing an observation-object rendering bug on the Logs page.
- New Build → create project → plan generated → plan review modal → **Approve plan** succeeded.
- Calibration modal → **Use simulated demo points** → 2/2 points saved.
- **Start build** → worksite approval card → tick attestation → **Approve** → job advanced to the first guided placement approval (live WebSocket update).
- Chat message "Show the materials I still need" returned an assistant reply in the UI.
- **STOP** button set controller state to `stopped`, cleared the pending approval and released held inputs.
- A simulated screenshot preview rendered with the simulated-backend watermark.

Not verified in the browser: real microphone/speech recognition and speech synthesis (no audio device/permission was exercised), file upload of reference images through the UI, mobile drawer layouts, and the full multi-step completion flow through the UI (the full completion flow is covered by the backend test with FakeBackend).

## Blocked / untested

| Area | Status | Reason |
| --- | --- | --- |
| Real Minecraft Java automation (focus, screenshots, inventory search, placement, verification) | **Blocked / untested** | No Minecraft Java process was running; Screen Recording and Accessibility preflight were false; no permissions were granted during this session |
| Global emergency hotkey on real desktop | **Untested** | Requires Input Monitoring permission and a real desktop session |
| PyAutoGUI fail-safe corner abort | **Untested** | Requires real backend and pointer movement |
| Freebuff official API calls | **Untested** | `FREEBUFF_API_KEY` was not set; no external call was made |
| NVIDIA NIM API calls | **Untested** | `NVIDIA_API_KEY` was not set; no external call was made. Settings, key handling, request body and consent checks are covered by unit/API tests |
| Ollama vision / chat | **Untested** | Ollama was not running and no model was installed |
| Custom OpenAI-compatible provider | **Untested** | No key/endpoint configured; only settings/secret handling tested |
| Browser speech recognition/synthesis | **Untested** | Not exercised in this session |
| Minecraft Bedrock | **Not supported / untested** | Backend targets a window named `Minecraft`; Bedrock launcher is installed but not validated |
| Autonomous arbitrary structure assembly, AI gathering search/travel/mining | **Not implemented** | See [LIMITATIONS.md](LIMITATIONS.md) |

## How to verify real mode yourself

1. Grant permissions ([PERMISSIONS.md](PERMISSIONS.md)).
2. Start Minecraft Java in a window, enter a test world in Creative mode, and stand in a flat clear area.
3. Run `./scripts/start.sh`, pair, create a small 3×3×3 Creative project, generate and approve the plan.
4. Calibrate the two Creative inventory points using a real screenshot.
5. Press Start, confirm the worksite, then aim at the target and approve one placement. Check that the block is placed, inputs are released, and a checkpoint is saved.
6. Press STOP and confirm the job stops and nothing moves. Reset the stop explicitly.
