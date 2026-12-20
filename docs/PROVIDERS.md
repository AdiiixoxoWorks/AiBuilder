# AI providers

The default AI provider is **NVIDIA NIM** using the free-endpoint vision model `nvidia/nemotron-3.5-super-vl-120b-a12b`. It requires an NVIDIA API key and internet access; create a free-tier key at <https://build.nvidia.com/settings> and add it on the AI Providers page. If no key is configured, cloud AI requests will not work until you add one. Mock (local rules) remains available for offline demos and tests.

## Provider comparison

| Provider | Network | Vision | Key | Notes |
| --- | --- | --- | --- | --- |
| Mock (local rules) | none | no | none | Deterministic planner and chat rules. Used by tests and the simulated demo. |
| Freebuff API (official) | external | **no** | `FREEBUFF_API_KEY` or Keychain | Official OpenAI-compatible endpoint `https://api.freebuff.page/v1`. Text chat only. **No images are ever sent to Freebuff.** |
| NVIDIA NIM (build.nvidia.com) | external | optional | `NVIDIA_API_KEY` or Keychain | Hosted OpenAI-compatible endpoint `https://integrate.api.nvidia.com/v1`. Free trial tier. **Cloud service, not offline.** |
| Ollama (local) | loopback only | optional | none | Local server at `http://127.0.0.1:11434`. Use a vision model such as `qwen2.5vl:7b` for screenshots and reference images. This is the offline option. |
| Custom OpenAI-compatible | external or local | optional | `MCB_OPENAI_API_KEY` or Keychain | Any HTTPS OpenAI-compatible endpoint (or local HTTP such as LM Studio). External image sharing is off until you enable it. |

## Freebuff official API

- Base URL: `https://api.freebuff.page/v1`
- Docs checked 2026-12-17 document text chat, models and health only. Image input is not documented, so this app treats Freebuff as **text-only** and never sends screenshots or reference images to it.
- Use your own `fb-free` API key. Usage follows your key's allowance and limits. Your desktop Freebuff model pool is not used.
- Get a key at <https://freebuff.com/account/api>, then either set `FREEBUFF_API_KEY` in the environment or paste the key on the **AI Providers** page (stored in the macOS Keychain under service `MinecraftBuilderAI`).
- Select a model from the catalog on the AI Providers page, save, then press **Test provider**.

## NVIDIA NIM (build.nvidia.com)

- Base URL: `https://integrate.api.nvidia.com/v1` (OpenAI-compatible chat completions).
- **This is a hosted cloud API, not offline.** It needs an internet connection. For offline use, choose **Ollama (local)** or **Mock (local rules)**.
- Get a free API key at <https://build.nvidia.com/settings> (no credit card; free trial tier with rate limits and NVIDIA's trial terms). Then set `NVIDIA_API_KEY` in the environment or paste the key on the **AI Providers** page (stored in the macOS Keychain under service `MinecraftBuilderAI`).
- The default model is `nvidia/nemotron-3.5-super-vl-120b-a12b`, listed by NVIDIA as a free endpoint and capable of vision. Add your key, then press **Test connection**. NVIDIA's free endpoint availability, rate limits, and terms can change.
- Model list (checked 2026-12-17 from `integrate.api.nvidia.com/v1/models`): `nvidia/nemotron-3.5-super-vl-120b-a12b` (vision), `nvidia/nemotron-3-ultra-550b-a55b`, `nvidia/nemotron-3.5-lightning-30b-a3b`, `nvidia/nemotron-3.5-bolt-e4b`, `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning`, `minimaxai/minimax-m3.1-flash`, `z-ai/glm-5.3-flash`, `moonshotai/kimi-k3.1-pro`, `qwen/qwen4-35b-a3b`, `google/gemma-3-12b-it`, `stepfun-ai/step-5-preview`, `poolside/laguna-xs-2.1`. Free endpoints and availability can change on build.nvidia.com.
- **Vision:** enable **Model supports image input** only for vision-capable models (for example `nvidia/nemotron-3.5-super-vl-120b-a12b`). External image sharing is still off by default and must be enabled separately before any screenshot or reference image is sent.
- JSON mode: this provider does not send `response_format`, because not every NIM model accepts it. The app parses the JSON object from the model's text reply.
- Text prompts, project context and chat messages are sent to NVIDIA. Do not send secrets or private data you do not want processed by NVIDIA.

## Ollama (local)

```bash
ollama pull qwen2.5vl:7b
ollama serve
```

Select **Ollama (local)** on the AI Providers page, choose a model and enable vision if the model supports it. Nothing leaves your Mac. Model downloads are several GB.

## Custom OpenAI-compatible

Set the base URL, model and optional vision support. Keys are stored in the Keychain or read from `MCB_OPENAI_API_KEY`. Local HTTP endpoints (for example `http://127.0.0.1:1234/v1`) are accepted.

## External image sharing

Screenshots and reference images are sent to an external provider only when **all** of these are true:

1. the active provider is external (`freebuff` never receives images regardless);
2. the provider supports vision;
3. **Allow external image sharing** is enabled in Settings or on the AI Providers page (default off).

Otherwise images stay local and the app reports that counts/analysis remain Unknown. Enabling external image sharing is logged as a warning. You can revoke it at any time.

## Secrets

- API keys are never returned to the browser, written to SQLite, or written to logs. The API returns only whether a key is configured.
- Keys are resolved from the environment first, then the macOS Keychain.
- Logs and chat messages are redacted for common secret patterns (`sk-...`, `Bearer ...`, key/token/password assignments).

## Provider failures

If a provider call fails (timeout, HTTP error, bad JSON, missing key), the app reports the error and takes no action. It does not silently switch to another provider. Plan generation falls back to the local planner only when the active provider is Mock; chat with a failing external provider returns an error message plus a local context summary and changes nothing.

## Testing a provider

`POST /api/v1/providers/test` (or **Test provider** in the UI) sends a minimal request. Results are shown in the UI and logged with latency and status. The test result is cleared when provider settings change.

### Blueprint proposal use

The Blueprint & Terrain page can optionally ask the active provider for a structured design proposal (`use_ai: true`). The provider must be configured and reachable; with no key the request fails with `provider_not_configured` and no blueprint is created. Provider rate limits return `429 provider_rate_limited`. Model JSON is parsed and validated by code; malformed or out-of-bounds proposals return `blueprint_ai_invalid`. Images are sent only when the provider supports vision and external image sharing is enabled.

### Manual live NVIDIA test

With a real key available in the environment (never committed):

```bash
cd backend
RUN_NVIDIA_LIVE=1 NVIDIA_API_KEY=your_key_here ../.venv/bin/python -m pytest tests/test_nvidia_live_manual.py -q -s
```

This makes a small real chat request and a blueprint proposal request against `https://integrate.api.nvidia.com/v1` with `nvidia/nemotron-3.5-super-vl-120b-a12b` (override with `NVIDIA_MODEL`). The test is skipped in normal runs. It was **not run** during the 2026-12-20 session because no key was available.
