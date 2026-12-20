# Install & run

## Prerequisites

- macOS 13+ (tested on macOS 27.0 arm64)
- Python 3.11+ (tested with 3.12)
- Node.js 20+ and npm (tested with Node 24 / npm 11)
- Optional: Minecraft Java Edition in a window; Ollama for local vision; a Freebuff API key for the official text API

## 1. Backend

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/pip install -e './backend[dev]'
```

This installs FastAPI, Uvicorn, Pydantic, Pillow, PyAutoGUI, pynput, keyring, httpx, python-multipart and pytest.

## 2. Frontend

```bash
cd frontend
npm install --no-audit --no-fund
npm run build
cd ..
```

The build output is `frontend/dist`, which the controller serves at `/`.

## 3. Run

### Simulated mode (safe, no real input)

```bash
./scripts/start-fake.sh
```

or:

```bash
cd backend
MCB_BACKEND=fake ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

The UI and sidebar clearly show **Simulated backend — no real Minecraft input**, and screenshots are watermarked.

### Real mode (macOS PyAutoGUI)

```bash
./scripts/start.sh
```

or:

```bash
cd backend
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Grant permissions first — see [PERMISSIONS.md](PERMISSIONS.md).

### Development mode

```bash
./scripts/dev.sh
```

Starts the controller on `127.0.0.1:8765` (fake backend by default) and Vite on `127.0.0.1:5173` with `/api` proxying. Open <http://127.0.0.1:5173>. `MCB_DEV_ORIGINS` allows the Vite origin.

## 4. Pair the browser

1. Open <http://127.0.0.1:8765>.
2. Read the pairing code from the controller terminal or from `~/Library/Application Support/MinecraftBuilderAI/pairing_code.txt`.
3. Enter it on the pairing screen. The code is single-use and rotates after pairing; a new code is written to the file for the next device.

The session is an HttpOnly, `SameSite=Strict` cookie valid for 24 hours. The CSRF token is returned by `/api/v1/session` and kept in memory by the frontend.

## Configuration

Copy `.env.example` for reference. The controller reads environment variables (it does not load `.env` automatically):

| Variable | Default | Purpose |
| --- | --- | --- |
| `MCB_PORT` | `8765` | Loopback port |
| `MCB_DATA_DIR` | `~/Library/Application Support/MinecraftBuilderAI` | SQLite, images, screenshots, logs |
| `MCB_BACKEND` | `macos` | `macos` (real input) or `fake` (simulated) |
| `MCB_PAIRING_CODE` | random | Optional fixed pairing code |
| `MCB_HOTKEY` | `<ctrl>+<alt>+<cmd>+s` | Global emergency-stop hotkey |
| `MCB_GAME_APP_NAMES` | `Minecraft` | Frontmost app names treated as the game |
| `MCB_DEV` / `MCB_DEV_ORIGINS` | off | Development CORS origins |
| `FREEBUFF_API_KEY` | unset | Freebuff official API key (or save in Keychain via UI) |
| `NVIDIA_API_KEY` | unset | NVIDIA NIM key from build.nvidia.com/settings (or save in Keychain via UI) |
| `MCB_OPENAI_API_KEY` | unset | Custom OpenAI-compatible key (or save in Keychain via UI) |

## Reset local data

Stop the controller, then delete the data folder (default `~/Library/Application Support/MinecraftBuilderAI`). This removes projects, plans, logs, screenshots, checkpoints and sessions. API keys in the Keychain are separate; remove them in Keychain Access under service `MinecraftBuilderAI` if desired.

## Uninstall

Remove `.venv`, `frontend/node_modules`, `frontend/dist` and the data folder. No system services or launch agents are installed.
