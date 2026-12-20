# Security & privacy

## Local-only by design

- The controller binds `127.0.0.1` only. It is not reachable from other machines.
- Allowed origins are `http://127.0.0.1:<port>`, `http://localhost:<port>`, `http://[::1]:<port>` and their HTTPS forms, plus explicitly configured `MCB_DEV_ORIGINS` in development.
- CORS preflight (`OPTIONS`) is rejected; this API is not intended for cross-origin use.
- Never forward the port, put it behind a reverse proxy, or expose it to the internet. Remote access is not supported.

## Pairing and sessions

- On first start the controller generates an 8-character pairing code (about 40 bits of entropy) and writes it to `pairing_code.txt` (mode `0600`) in the data folder and to the terminal.
- Pairing is rate-limited (5 attempts per 5 minutes per client). Wrong codes return 401.
- A successful pairing creates a random session token stored **hashed** (SHA-256) in SQLite and sets an HttpOnly, `SameSite=Strict` cookie valid for 24 hours. The pairing code rotates after each successful pairing.
- The CSRF token is returned by `GET /api/v1/session` and must be sent in `X-MCB-CSRF` on every `POST`, `PUT`, `PATCH` and `DELETE`. Missing or wrong tokens return 403.
- Origin (and Referer, when present) is checked on API requests. A disallowed origin returns 403.
- `POST /api/v1/unpair` revokes the session and clears the cookie.
- The WebSocket requires a valid session cookie and an allowed Origin; otherwise it closes with 4401/4403. The browser can only send `ping` over the WebSocket; all commands go through authenticated HTTP endpoints.

## Security headers

- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: no-referrer`
- `X-Frame-Options: DENY`
- `Permissions-Policy: camera=(), geolocation=(), microphone=(self)`
- `Cache-Control: no-store` on API responses
- `Content-Security-Policy` on HTML: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ws: wss:; media-src 'self' blob:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'`

## Input validation

All request bodies use Pydantic models with `extra="forbid"` where applicable, length limits and numeric bounds. Action proposals pass the deterministic validator (`backend/app/safety.py`):

- allowlisted action types only;
- exact parameter allowlists per action type;
- bounded look/move/wait values;
- Creative-only actions rejected in Survival; flight rejected in Survival;
- mutating actions must require verification;
- low-confidence proposals rejected;
- Creative block selection requires saved calibration and safe search text.

## No arbitrary execution

There is no shell endpoint, no code execution, no file browser, no arbitrary URL fetch and no arbitrary key typing. The only keys the input controller can press are game controls (`w a s d space shift e esc 1–9`). The logs page is a read-only viewer with export, not a shell.

## Secrets

- API keys are stored in the macOS Keychain (service `MinecraftBuilderAI`) or read from environment variables (`FREEBUFF_API_KEY`, `NVIDIA_API_KEY`, `MCB_OPENAI_API_KEY`). They are never written to SQLite, returned to the browser, or logged.
- `GET /api/v1/providers` returns only whether a key is configured.
- Logs and chat messages pass through `redact()` to mask common secret patterns.
- The frontend keeps the CSRF token in memory only; the session cookie is HttpOnly and not readable by JavaScript.

## Privacy

- No telemetry, analytics or crash reporting is sent anywhere.
- Projects, plans, reference images, screenshots, checkpoints and logs stay in the local data folder.
- External AI providers are called only when selected and used. Freebuff never receives images. Other external providers receive images only when vision is enabled and external image sharing is explicitly turned on.
- Voice recognition/synthesis uses the browser's built-in Web Speech API; audio handling is controlled by the browser/OS.

## Data retention

- Screenshots are pruned to the retention setting (default 80 per project).
- Logs can be cleared per project from Settings or Logs; deleting a project removes its plans, images, screenshots, checkpoints and logs.
- Unpairing revokes the browser session but keeps local project data.

## Threat model notes

- The main risk is a malicious local webpage trying to drive the local API. Origin checks, CSRF tokens, `SameSite=Strict` cookies and WebSocket auth block that.
- A local process running as your user can read the data folder and call the API; this is outside the threat model for a local single-user app.
- The AI provider is treated as untrusted: its output is validated and approval-gated. A compromised provider cannot directly send input.
- Do not run the controller with elevated privileges. Do not expose the port.
