# Environment audit

Recorded 2026-12-17 on the user's Mac.

| Item | Observed |
| --- | --- |
| OS | macOS 27.0 (build 26A428), arm64 |
| Python (project venv) | 3.12.16 |
| Node.js / npm | v24.22.1 / 11.19.1 |
| Project venv | `.venv` at repository root with backend dependencies and pytest installed |
| Frontend dependencies | `frontend/node_modules` installed; `frontend/dist` built |
| Minecraft process | None running (`pgrep` found no Minecraft process) |
| Minecraft installation | `Minecraft Bedrock Launcher.app` and `Blockintosh.app` present; Blockintosh Bedrock is running through Wine. Prism Launcher and Modrinth App are installed with Java instances (`Adi_s World`, `Wildcraft S3`). No Java Minecraft process was running |
| Screen Recording / Accessibility | Preflight returned false during this session (permissions not granted to the controller process) |
| Ollama | Not running on `127.0.0.1:11434` |
| `FREEBUFF_API_KEY` | Not set |
| `NVIDIA_API_KEY` | Not set |
| `MCB_OPENAI_API_KEY` | Not set |
| Controller binding | `127.0.0.1:8765` only |
| Data folder (default) | `~/Library/Application Support/MinecraftBuilderAI` (tests and preview used temporary folders) |

## Implications

- The real macOS PyAutoGUI backend could not be exercised end to end. All automated and browser verification used the watermarked `FakeBackend`.
- The installed Minecraft is the Bedrock launcher. This app's real backend targets a window/app named `Minecraft` (Java Edition convention) and has not been validated with Bedrock. Install/launch Minecraft Java Edition, or set `MCB_GAME_APP_NAMES` if your Java window reports a different app name, and test carefully.
- Before real use: grant Screen Recording, Accessibility and Input Monitoring, start Minecraft Java in a window, and run a small test build with the emergency stop hotkey and STOP button ready.
- External providers (Freebuff, Ollama, custom OpenAI-compatible) were not called; only the local Mock provider and secret-handling paths were tested.
