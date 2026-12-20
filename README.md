# Minecraft Builder AI

A local web app that helps you plan and build Minecraft structures using **only visible mouse and keyboard input**. It combines a React/TypeScript workstation UI with a Python/FastAPI controller that runs on your Mac.

> **Status:** backend (including the validated voxel blueprint and terrain-adaptive pipeline), frontend and automated tests are complete and passing for the simulated (`fake`) backend. Real Minecraft GUI automation and a real NVIDIA API request have **not** been run on this machine yet (no Minecraft process was running, permissions were not granted, and `NVIDIA_API_KEY` was not set). See [docs/TESTING.md](docs/TESTING.md), [docs/BLUEPRINT_PREVIEW.md](docs/BLUEPRINT_PREVIEW.md) and [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

## What it does

- **Design brief → validated voxel blueprint** — describe a build, add optional reference images, choose Creative or Survival, then generate an editable 3D voxel blueprint in Exact-Coordinate Mode (dimensions or two inclusive world corners + front direction) or Terrain-Adaptive Mode (guided terrain survey, footprint evaluation, stepped foundation).
- **Blueprint & Terrain workspace** — interactive 3D orbit/zoom/pan preview, top-down layer plans, front/side elevations, block selection with exact coordinates, add/remove/paint/replace-material edits, undo/redo, scoped regeneration, saved versions, exact material stacks, approval.
- **Plan review & approval** — review, revise by instruction, edit fields, approve a specific blueprint and plan version. Editing the blueprint, regenerating it, or substituting materials resets approval. A stale blueprint cannot be approved or started.
- **Guided building** — every placement is a guided `place_at_crosshair` step. You aim the crosshair, confirm the attestation, and approve each placement. The controller selects the hotbar slot, clicks, releases inputs, captures before/after screenshots and verifies the change.
- **Survival bill of materials** — finish lines plus raw-input lines from recipe trees. Remaining = required − max(visually confirmed, user confirmed). AI estimates are never subtracted. Readiness must be confirmed before a Survival job can start.
- **Approval Center** — worksite confirmation, every placement/removal/mining action, view changes and gathering authorization each ask for explicit approval. Chat and voice can never approve.
- **Safety controller** — independent of AI, voice and network. Emergency Stop releases all inputs and latches off; browser disconnect pauses automation after a grace period; focus loss stops input; PyAutoGUI fail-safe and a global hotkey are available on the real backend.
- **Chat & voice** — text chat and browser speech recognition/synthesis share project state. Low-confidence voice input asks for clarification and changes nothing. "Stop speaking" only controls audio.
- **Checkpoints & recovery** — a checkpoint is saved after each verified step and on pause/stop. After a controller restart, jobs are marked interrupted and never auto-resume; recovery requires confirming a fresh screenshot.
- **AI providers** — NVIDIA NIM is the default, using `nvidia/nemotron-3.5-super-vl-120b-a12b` (NVIDIA free endpoint; requires your own API key and internet). Mock rules remain available for offline demos/tests, alongside Freebuff, local Ollama and custom OpenAI-compatible endpoints. External image sharing is off by default.
- **Logs, screenshots, projects** — local SQLite, local image/screenshot folders, timestamped logs with secret redaction, `.txt`/`.ndjson` export, retention pruning.

## Voxel blueprint & terrain workflow

The blueprint pipeline is implemented end to end in the backend, planner, engine, frontend and tests:

- **Canonical blueprint** — deterministic voxel generator, validation, local/world coordinate transform for all four orientations, exact layer/material totals, stack report, protected areas and terrain metadata. Blueprint versions and terrain surveys are persisted in SQLite (migration 2).
- **Edits and regeneration** — add, remove, paint, replace material, dimensions/orientation rebuild, scoped regeneration (all, palette, roof, foundation, layer, section), undo/redo for block edits, and restore any saved version as a new version. Every change recalculates materials and steps and resets approval.
- **Exact-Coordinate Mode** — inclusive corner bounds, negative coordinates, front-facing direction, optional height override, bounds-locked block validation. All blocks stay inside the approved region.
- **Terrain-Adaptive Mode** — honest manual location capture (screenshots cannot be read for coordinates), guided survey with confirmed/estimated/unknown cells, protected cells, footprint evaluation, stepped or pillar foundations, fill limits, and approval-gated excavation. Terrain is a guided survey, not an automatic 3D scan.
- **AI proposals** — optional structured JSON proposal from the active provider (NVIDIA default), validated by code through the same voxel validator. Provider errors are reported; there is no silent model substitution. See [docs/BLUEPRINT_PREVIEW.md](docs/BLUEPRINT_PREVIEW.md).
- **Plan and job integration** — plan finish materials and guided steps derive from current blueprint voxels; steps list exact world coordinates in foundation/terrain → walls → roof → details order and are chunked into approval-gated placements. Starting or approving with a stale blueprint is refused.

**Guided aim by default; experimental auto-build option:** every placement is a `place_at_crosshair` step that you aim and approve. An opt-in Auto-build mode (job panel) uses an entered player pose and mouse scale to walk the character along the footprint edge, aim at each block and place it with one approval. It estimates position from its own moves, so it is experimental and pauses when a block is out of reach; a click does not prove the correct block was placed at the requested coordinate. Real Minecraft GUI construction with a real session has not been tested yet. See [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

## Hard safety boundary

- **GUI-only.** No mods, RCON, Minecraft commands (`/fill`, `/setblock`, `/give`), world-file or memory access, schematic pasting, protocol bots, or anti-cheat bypasses.
- **Loopback only.** The controller binds `127.0.0.1` and refuses non-local origins. Never forward or expose the port.
- **Authenticated local session.** One-time pairing code → HttpOnly `SameSite=Strict` cookie, CSRF header on mutations, Origin/Referer checks, authenticated WebSocket, rate limits.
- **AI proposes, the controller decides.** AI output is only a structured `ActionProposal`; the deterministic validator in `backend/app/safety.py` allowlists action types, parameters and bounds before anything reaches the input controller.
- **No arbitrary execution.** No shell, code execution, file browser or arbitrary typing. Only game-control keys are exposed.
- **Secrets stay out of the browser, logs and SQLite.** API keys live in the macOS Keychain (or environment variables) and are redacted from logs.

## Requirements

- macOS (the real GUI backend uses PyAutoGUI + Cocoa queries; Linux/Windows are not supported for real input)
- Python 3.11+ (tested with 3.12)
- Node.js 20+ and npm (tested with Node 24)
- Minecraft: Java Edition running in a window (default window/app name `Minecraft`; configurable with `MCB_GAME_APP_NAMES`). Minecraft Bedrock is not validated.

## Quick start

```bash
# 1. Backend environment
python3 -m venv .venv
.venv/bin/pip install -e './backend[dev]'

# 2. Frontend build
cd frontend && npm install --no-audit --no-fund && npm run build && cd ..

# 3. Try it safely with the simulated backend (no real input)
./scripts/start-fake.sh
```

Open <http://127.0.0.1:8765>, enter the pairing code from the terminal or from `~/Library/Application Support/MinecraftBuilderAI/pairing_code.txt`, and create a project.

For real Minecraft input:

```bash
./scripts/start.sh
```

Before the first real run, grant **Screen Recording**, **Accessibility** and **Input Monitoring** to your terminal/Python, and read [docs/PERMISSIONS.md](docs/PERMISSIONS.md).

## First build (Creative)

1. **New Build** → name, description, dimensions, style, optional reference images → **Create project & generate plan**.
2. Review the plan modal. Revise or edit if needed, then **Approve plan**. Nothing runs yet.
3. Open **Calibrate** in the control rail and mark the two Creative inventory points (search box and first result). In simulated mode you can use the demo points.
4. Press **Start build**. Confirm the worksite approval.
5. For each guided placement: aim the crosshair in Minecraft at the planned spot, tick the attestation, and press **Approve**. The controller selects the block, places it, verifies the screenshot change and saves a checkpoint.
6. Use **Pause**, **STOP** (emergency stop) or the global hotkey at any time. **STOP** latches off until you explicitly reset it.

Survival mode adds the Materials tab: confirm counts, resolve blocks/substitutes, press **Ready to Build**, then start. AI-assisted gathering requires a separate approval and still asks for approval per removal/mining action.

## Project layout

```
backend/
  app/
    main.py            FastAPI app factory, routes, WebSocket, static UI serving
    engine.py          Job engine: observe → validate → approve → act → release → verify → checkpoint
    safety.py          Deterministic action validator and allowlists
    planner.py         Plan generation, revisions, approval, materials/BOM, substitutes
    materials.py       Material catalog, recipes, display names
    chat.py            Chat/voice command handling and safety refusals
    suggestions.py     AI suggestions (accept/reject/edit/ask)
    auth.py            Pairing, sessions, CSRF, Origin checks, rate limits
    secrets.py         Keychain/environment secret lookup
    imaging.py         Image validation, local analysis, signatures, diffs
    automation/        Input controller + FakeBackend + macOS PyAutoGUI backend + hotkey
    providers/         Mock, Freebuff (text-only), Ollama, OpenAI-compatible
  tests/               pytest suite (FakeBackend, temp data folders)
frontend/
  src/                 React + TypeScript + Tailwind UI
  dist/                Production build served by the controller
docs/                  Architecture, install, permissions, providers, voice, security, API, testing, limitations
scripts/               start.sh, start-fake.sh, dev.sh, test.sh
samples/               Example project brief and reference image
```

## Tests

```bash
./scripts/test.sh
# or separately:
cd backend && ../.venv/bin/python -m pytest tests -q
cd frontend && npm run build
```

The backend suite uses the watermarked `FakeBackend` and temporary data folders. It covers the safety validator, auth/CSRF/Origin/WS, planner/BOM/revisions, approvals, full Creative job completion, pause/resume/stop, browser-disconnect pause, recovery after restart, Survival readiness/gathering, chat safety, and secret redaction. See [docs/TESTING.md](docs/TESTING.md) for the latest results.

## Documentation

- [Architecture & safety model](docs/ARCHITECTURE.md)
- [Install & run](docs/INSTALL.md)
- [macOS permissions](docs/PERMISSIONS.md)
- [AI providers](docs/PROVIDERS.md)
- [Voice & chat](docs/VOICE.md)
- [Security & privacy](docs/SECURITY.md)
- [API & WebSocket reference](docs/API.md)
- [Testing & test report](docs/TESTING.md)
- [Environment audit](docs/ENVIRONMENT_AUDIT.md)
- [Limitations](docs/LIMITATIONS.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)

## Configuration

Environment variables are documented in [.env.example](.env.example). The controller does not load `.env` automatically; export variables in your shell or launch script. Data defaults to `~/Library/Application Support/MinecraftBuilderAI` and can be changed with `MCB_DATA_DIR`.
