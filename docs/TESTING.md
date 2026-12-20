# Testing & test report

Date: 2026-12-20. Environment: macOS 27.0 (arm64), Python 3.12.16, Node 24.22.1, npm 11.19.1.

## Automated backend tests

Command:

```bash
cd backend && ../.venv/bin/python -m pytest tests -q
```

Result: **89 passed, 1 skipped, 0 failed** (warnings only: Starlette TestClient httpx deprecation and Pillow `getdata` deprecation). The skipped test is the opt-in live NVIDIA test.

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
| `tests/test_blueprint_pipeline.py` | 27 | Deterministic blueprint drives plan materials/steps and foundation-first order; exact corners, negative coordinates, inclusive bounds, height override rejection, north/south/east/west transform and front tests; edits/regeneration/rebuild recalculate materials and reset approval; version list/snapshot/restore; imported blueprint validation; terrain survey validation, honest location capture, footprint evaluation, protected cells, stepped fill vs support pillars, fill/excavation limits, approval-gated removal steps, unknown cells lower confidence; mocked AI proposal accepted/rejected, provider rate-limit and missing-key errors without substitution; bootstrap/detail contract; full simulated job completion from blueprint plan with exact-coordinate placement approvals and restart persistence; saved material checklist progress validation, clamping on blueprint edits, removal pruning, reset and restart persistence |
| `tests/test_nvidia_live_manual.py` | 1 (skipped unless opted in) | Manual live NVIDIA chat + blueprint proposal test. Run with `RUN_NVIDIA_LIVE=1 NVIDIA_API_KEY=... ../.venv/bin/python -m pytest tests/test_nvidia_live_manual.py -q -s` |

## Frontend build

Command:

```bash
cd frontend && npm run build
```

Result: **passed** — `tsc --noEmit` clean, Vite production build produced `frontend/dist` (JS ~520 kB, CSS ~44 kB; Vite only warns that the single chunk is above 500 kB).

## Blueprint & Terrain UI (2026-12-20)

- New **Blueprint & Terrain** page: generate (Exact / Terrain-Adaptive), interactive orbit/zoom/pan 3D preview, top/front/side views, block inspector and edits, material replacement, geometry rebuild, scoped regeneration, saved version restore, approval, exact material checklist, location capture, terrain survey editor with grid helper, protected areas, footprint evaluation.
- New Build now has an explicit construction-mode selector and corrects the payload to only backend-allowed project fields (extra fields were rejected by strict request validation). Terrain-Adaptive projects open the Blueprint & Terrain page after creation.
- Plan review text now labels finish materials as exact blueprint counts.
- Added the step-by-step placement guide (current-step blocks outlined in teal, earlier steps dimmed and visible, future blocks hidden, prev/next/select and optional full-blueprint toggle) and saved material checklist progress (per-material gathered count/checkbox, remaining, overall progress bar, reset all).
- The frontend build and type check pass. Real browser interaction with the new page, including the guide highlighting and checklist controls, has not yet been clicked through in this session; verify visually in the browser.

## Browser verification (FakeBackend, 2026-12-17 baseline)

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
| Real Minecraft Java automation (focus, screenshots, inventory search, placement, verification, exact-coordinate placement accuracy) | **Blocked / untested** | No Minecraft Java process was running; Screen Recording and Accessibility preflight were false; no permissions were granted during this session. The blueprint job flow is covered only with FakeBackend |
| Global emergency hotkey on real desktop | **Untested** | Requires Input Monitoring permission and a real desktop session |
| PyAutoGUI fail-safe corner abort | **Untested** | Requires real backend and pointer movement |
| Freebuff official API calls | **Untested** | `FREEBUFF_API_KEY` was not set; no external call was made |
| NVIDIA NIM API calls (chat and blueprint proposal) | **Untested** | `NVIDIA_API_KEY` was not set; no external call was made. Settings, key handling, request body, consent checks and mocked blueprint proposal/error handling are covered by unit/API tests. Use `tests/test_nvidia_live_manual.py` with `RUN_NVIDIA_LIVE=1` to verify live |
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
