# Architecture & safety model

## Components

```
Browser (React UI, 127.0.0.1:8765)
  │  HTTP API + WebSocket (cookie session, CSRF, Origin checks)
  ▼
FastAPI controller (backend/app/main.py)
  ├─ AuthManager        pairing, sessions, CSRF, Origin, rate limits
  ├─ Blueprint          deterministic voxel generator, validation, orientation transform, edits/regeneration, terrain adaptation, AI proposal validation, material checklist
  ├─ Planner            brief + references → validated Blueprint → Plan (materials, steps)
  ├─ ChatService        chat/voice commands, safety refusals, plan revisions
  ├─ SuggestionService  optional design suggestions
  ├─ ProviderRegistry   Mock / Freebuff / Ollama / OpenAI-compatible
  ├─ EventHub           activity log + WebSocket event queue
  ├─ Engine             job state machine, approvals, checkpoints, recovery
  ├─ InputController    guard checks, held-input tracking, release_all
  └─ AutomationBackend  FakeBackend (simulated) or MacOSBackend (PyAutoGUI)
```

The frontend is a static Vite build served by the controller. In development, Vite proxies `/api` to the controller.

## Data flow for a build

1. **Project** — stored in SQLite with brief, mode, dimensions, style, palette preference, restrictions and protected structures.
2. **References** — PNG/JPEG/WebP uploads (max 8 MB, max 6–8 per project) are validated, stored under the data folder and analyzed locally for colors/composition. External vision is used only when you select a vision provider and enable external image sharing. Freebuff never receives images.
3. **Plan** — `planner.generate_plan` produces a validated `Plan`: design interpretation, evidence/uncertainties, dimensions, layout, entrance, structural elements, roof, palette, materials (finish + input lines), phases, steps, dependencies, tools, safety considerations, verification criteria, revisions.
4. **Blueprints & terrain** — `POST /blueprint/generate` generates and validates a voxel blueprint, persists a new version in `blueprints`, and rebuilds the plan's materials and steps from those voxels. Terrain-Adaptive Mode uses the saved survey in `terrain_surveys` and records fill/cut/protected/unknown cells. Editing, regenerating or restoring a version writes a new blueprint snapshot.
5. **Approval** — `POST /projects/{id}/plan/approve` or `/blueprint/approve` records the approver, time and note. Approval checks that the current blueprint id and design hash match the plan (`409 blueprint_stale` otherwise) and marks the blueprint approved. Editing the blueprint/plan, regenerating, substituting materials or revising by instruction resets approval to draft.
6. **Job start** — the engine checks: approved plan, mode match, current blueprint hash match, no blueprint validation errors, no latched emergency stop, permissions, calibration (Creative), materials readiness (Survival), and browser presence. A job starts in `waiting_approval` for worksite confirmation.
7. **Step execution** — for each executable step:
   - validate the action again with `safety.validate_action` (mode, parameters, bounds, calibration, confidence);
   - if approval is required, create an `Approval` and wait for an explicit decision with attestation;
   - wait for Minecraft focus (up to 20 s) before sending input;
   - execute bounded primitives through `InputController` (which checks the guard before every input);
   - release all inputs;
   - capture a post-action screenshot and verify the expected change;
   - save a checkpoint; retry a failed verification at most twice with fresh approval.
8. **Completion** — a job is `completed` only when every executable step is verified. Otherwise it ends `paused`, `stopped`, `failed` or `interrupted`.

## Engine state machine

States: `idle`, `running`, `waiting_approval`, `paused`, `stopped`.

- `running → waiting_approval` when a step needs approval.
- `running/waiting_approval → paused` on user pause, browser disconnect beyond grace, manual control, focus loss, or a recoverable error.
- any active state → `stopped` on emergency stop (web button, chat "stop", global hotkey, PyAutoGUI fail-safe). Stop is **latched**: starting a job fails until `POST /controller/reset-stop`. Reset never resumes anything.
- `paused → running/waiting_approval` only by explicit `POST /jobs/{id}/resume` with `confirm: true`.
- On controller startup, jobs left `running`, `waiting_approval` or `paused` are marked `interrupted`; pending job approvals are expired. Recovery requires `confirm_world: true` and a fresh screenshot, and leaves the job `paused` for an explicit resume.

## Approval model

Approval kinds: `worksite`, `aim` (guided placement), `action`, `view_change`, `gathering`, `substitution`.

- Every placement in generated plans is `place_at_crosshair` with `guided_aim: true`, so every placement is approval-gated.
- Removals and mining always require approval and an attestation, even in Creative.
- Approvals are single-use and bound to the specific proposed action/iteration. Stale or expired approvals are rejected.
- Chat and voice cannot approve. The API requires the approval ID and, where required, `attestation_confirmed: true`; the UI requires ticking the attestation checkbox.
- Approving a plan does not approve its actions; starting a job does not approve its worksite; approving a worksite does not approve placements.

## Safety controller

`InputController` wraps the backend with a guard callback evaluated before every input. The guard blocks input when:

- emergency stop is latched;
- the controller is paused or not in an active job state;
- Minecraft is not the frontmost app (focus loss);
- the backend reports missing permissions;
- the backend is the real macOS backend and the pointer is in the fail-safe corner (PyAutoGUI raises `FailSafeException`).

`release_all()` releases every tracked key and mouse button. It is called on stop, pause, focus loss, errors and job end.

The safety controller does not depend on the AI provider, the browser, speech recognition or the network. If the browser WebSocket disconnects, the engine pauses after the configured grace period (default 6 s, minimum 2 s).

## GUI-only boundary

Allowed action types (`safety.ALLOWED_ACTION_TYPES`): `observe`, `wait`, `select_hotbar_slot`, `stop_movement`, `open_creative_inventory`, `close_screen`, `look`, `move`, `jump`, `creative_select_block`, `place_at_crosshair`, `remove_at_crosshair`, `mine_at_crosshair`.

Allowed keys: `w a s d space shift e esc 1–9`. No chat, command, function or arbitrary text keys. `creative_select_block` accepts only an allowlisted block ID, a safe search query (`[a-z0-9 _-]{1,40}`) and a hotbar slot 1–9, and requires saved calibration points. There is no shell, file, network or code-execution action.

## Guided aim and auto-build

The planner compiles placements as guided steps with the exact blueprint world coordinates in each step hint: by default the human aims the crosshair at the planned spot and attests to it. An opt-in Auto-build mode (`backend/app/autobuild.py`, settings stored as `auto_build`) stores the player's start pose and mouse degrees-per-pixel. For each placement the engine chooses a stance on a one-block ring outside the blueprint footprint, walks there with bounded W holds, turns with bounded relative mouse moves, aims at a visible support face, and right-clicks once. It keeps an estimated pose in the job record and never reads coordinates from the screen. It does not handle obstacles, uneven terrain, or blocks with no reachable support face; it pauses for help in those cases.

## Storage

Data folder (default `~/Library/Application Support/MinecraftBuilderAI`, mode `0700`):

   - `mcb.sqlite3` — projects, plans, versioned blueprints (`blueprints`), terrain surveys (`terrain_surveys`), jobs, approvals, checkpoints, suggestions, chat messages, logs, settings, sessions (hashed tokens only), screenshots metadata.
- `projects/<project_id>/` — uploaded reference images.
- `screenshots/<project_id>/` — captured screenshots (pruned by retention setting, default 80).
- `pairing_code.txt` — current one-time pairing code (mode `0600`).

API keys are never stored in SQLite; they live in the macOS Keychain (service `MinecraftBuilderAI`) or environment variables (`NVIDIA_API_KEY`, `FREEBUFF_API_KEY`, `MCB_OPENAI_API_KEY`).
