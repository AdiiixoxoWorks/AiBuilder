# API & WebSocket reference

Base URL: `http://127.0.0.1:8765/api/v1`

All endpoints except `GET /health`, `GET /session` and `POST /pair` require the session cookie. Mutations (`POST`, `PUT`, `PATCH`, `DELETE`) also require `X-MCB-CSRF: <token>` and an allowed `Origin`. Errors return `{"detail": "...", "code": "...", "data": {...}}` (validation errors return FastAPI's 422 shape).

## Auth & system

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Public health check (`local_only: true`) |
| GET | `/session` | Session state and CSRF token |
| POST | `/pair` | `{code, device_name}` → sets session cookie, returns CSRF token |
| POST | `/unpair` | Revoke current session |
| GET | `/bootstrap?project_id=` | Projects, jobs, active project detail, controller, provider, general settings, app info |
| GET | `/settings` | General settings, provider, calibration, controller info |
| PATCH | `/settings` | Update general settings (voice, conversation mode, intervals, retention, external image consent, controller backend) |
| PUT | `/settings/calibration` | `{name: "creative_search"\|"creative_first_result", x, y}` normalized 0–1 |
| DELETE | `/settings/calibration/{name}` | Clear one calibration point |
| GET | `/controller/status` | Engine state, pending approval, progress, held inputs, permissions, hotkey, calibration |
| POST | `/controller/pause` | Pause active job |
| POST | `/controller/stop` | Emergency stop (latches off, releases inputs) |
| POST | `/controller/reset-stop` | Reset the stop latch (never resumes) |
| POST | `/controller/screenshot` | Capture a screenshot (`{project_id?}`) |
| POST | `/controller/movement` | Manual bounded movement (`{project_id?, direction, duration_ms}`) |
| POST | `/controller/movement/stop` | Release manual movement inputs |
| POST | `/controller/look` | Manual bounded look (`{project_id?, dx, dy}`) |
| POST | `/controller/voice-state` | Report browser voice state for diagnostics |

## Projects & references

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/projects` | List projects |
| POST | `/projects` | Create project (name, description, mode, footprint_w/d, height, style, palette_pref, complexity, restrictions, protected_structures, notes) |
| GET | `/projects/{id}` | Project detail (plan, jobs, approvals, checkpoints, screenshots, references, suggestions, chat, recovery) |
| PATCH | `/projects/{id}` | Update project fields |
| DELETE | `/projects/{id}` | Delete project and local files (blocked while a job is active) |
| POST | `/projects/{id}/references` | Multipart upload of PNG/JPEG/WebP images (max 8 MB each, max 6–8 per project) |
| GET | `/references/{image_id}/image` | Fetch a reference image |
| DELETE | `/projects/{id}/references/{image_id}` | Delete a reference image |

## Plans, chat, suggestions

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/projects/{id}/plan/generate` | Generate a plan from the brief and references |
| POST | `/projects/{id}/plan/revise` | `{instruction}` → new plan version, status draft |
| PATCH | `/projects/{id}/plan` | Edit title/interpretation/style/dimensions/palette_names/notes; resets approval |
| POST | `/projects/{id}/plan/approve` | `{note?}` → approve current version |
| POST | `/projects/{id}/chat` | `{message, source: "text"\|"voice", confidence?}` → `{reply, user_message, assistant_message, requires_clarification?}` |
| POST | `/projects/{id}/suggestions/evaluate` | Run suggestion review |
| POST | `/suggestions/{id}/accept` | Accept a suggestion (creates a draft plan revision if it changes the plan) |
| POST | `/suggestions/{id}/reject` | Reject a suggestion |
| POST | `/suggestions/{id}/ask` | `{question}` → explanation |
| PATCH | `/suggestions/{id}` | Edit suggestion text fields |

## Approvals

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/approvals?project_id=&status=` | List approvals |
| POST | `/approvals/{id}/approve` | `{attestation_confirmed, note?}` → approve active or gathering approval |
| POST | `/approvals/{id}/reject` | `{note?}` → reject |

Approvals are single-use. Active job approvals require `attestation_confirmed: true` when the approval has an attestation. Stale approvals return 409.

## Materials (Survival BOM)

| Method | Path | Purpose |
| --- | --- | --- |
| PATCH | `/projects/{id}/materials/{requirement_id}` | Update `user_confirmed`, `visually_confirmed`, `estimated_quantity`, `blocked_reason`/`clear_blocked`, or apply `substitute_material_id` (+ `substitute_name`) |
| POST | `/projects/{id}/materials/recalculate` | Rebuild input lines from recipes |
| POST | `/projects/{id}/materials/generate-gathering-plan` | Build gathering checklist from remaining lines |
| POST | `/projects/{id}/materials/gather/start` | Create a gathering approval request (Survival, approved plan, missing materials) |
| POST | `/projects/{id}/materials/ready` | Confirm readiness (all finish lines Ready, no blocks/pending substitutes) |
| POST | `/projects/{id}/materials/refresh-inventory` | Capture a screenshot and optionally ask a vision provider for visible counts |

Ledger rule: `remaining = required − max(visually_confirmed, user_confirmed)`. `estimated_quantity` is informational and never subtracted.

## Jobs, checkpoints, recovery

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/projects/{id}/jobs` | Start a job from the approved plan (checks mode, readiness, calibration, permissions, stop latch) |
| GET | `/jobs/{id}` | Job and latest checkpoint |
| POST | `/jobs/{id}/pause` | Pause running/waiting job |
| POST | `/jobs/{id}/resume` | `{confirm: true, note?}` → resume paused job |
| GET | `/projects/{id}/checkpoints` | List checkpoints |
| GET | `/jobs/{id}/recovery` | Recovery summary, checkpoint, unresolved issues |
| POST | `/jobs/{id}/recovery/preview` | Capture a fresh screenshot and compare with the checkpoint |
| POST | `/jobs/{id}/recover` | `{confirm_world: true, note?}` → load checkpoint as paused (never auto-resumes) |

## Logs, screenshots, providers

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/logs?project_id=&limit=&level=&category=&after_id=` | Activity logs |
| GET | `/logs/export?project_id=&format=txt\|ndjson` | Export logs |
| DELETE | `/projects/{id}/logs` | Clear project logs |
| GET | `/screenshots/latest?project_id=` | Latest screenshot metadata |
| GET | `/screenshots?project_id=&limit=` | List screenshots |
| GET | `/screenshots/{id}/image` | Fetch screenshot image |
| GET | `/providers` | Provider catalog, active settings, key presence, status |
| PATCH | `/providers` | Update provider settings; `api_key` is write-only |
| POST | `/providers/test` | `{provider_id?}` → test the active or specified provider |

## WebSocket

`GET /api/v1/ws` (WebSocket). Requires the session cookie and an allowed Origin. The server sends JSON frames `{type, data, ts}`. The client may send `{"type":"ping"}` and receives `{"type":"pong"}`. No control commands are accepted over the WebSocket.

Event types: `hello`, `presence`, `pong`, `controller`, `activity`, `focus_wait`, `approval`, `plan`, `job`, `project`, `materials`, `inventory`, `screenshot`, `checkpoint`, `suggestions`, `provider`, `settings`, `chat`, `voice`, `pause`, `stop`, `logs_cleared`.

If the last browser WebSocket disconnects, the engine pauses an active job after the configured grace period (default 6 s).
