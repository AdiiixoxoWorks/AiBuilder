"""OpenAI-compatible providers: official Freebuff API and custom endpoints."""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlparse

import httpx

from ..models import ProviderChatResult
from .base import (
    AIProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderPrivacyError,
    ProviderRateLimit,
    ProviderResponseError,
    ProviderTimeout,
    data_url,
    elapsed_ms,
    messages_with_system,
)

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_MODELS = [
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3-ultra-550b-a55b",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "nvidia/nemotron-3.5-bolt-e4b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    "minimaxai/minimax-m3.1-flash",
    "z-ai/glm-5.3-flash",
    "moonshotai/kimi-k3.1-pro",
    "qwen/qwen4-35b-a3b",
    "google/gemma-3-12b-it",
    "stepfun-ai/step-5-preview",
    "poolside/laguna-xs-2.1",
]

FREEBUFF_BASE_URL = "https://api.freebuff.page/v1"
FREEBUFF_MODELS = [
    "beam/beam-1.0",
    "nvidia/nemotron-3.5-lightning",
    "glyph/glyph-cluster",
    "upstage/solar-mini-4",
    "upstage/solar-pro-4",
    "deepseek/deepseek-v4-flash-slow",
    "deepseek/deepseek-v4-flash",
    "deepseek/deepseek-v4-flash-fast",
    "muse/muse-spark-1.3",
    "openai/gpt-6-luna",
    "muse/muse-ember",
    "anthropic/claude-haiku-5.5",
    "openai/gpt-6.1-terra",
]


def _extract_content(data: dict[str, Any]) -> str:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        raise ProviderResponseError("Provider response has no choices[0].message")
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        if parts:
            return "".join(parts).strip()
    raise ProviderResponseError("Provider response content is empty or unsupported")


def _request_json(method: str, url: str, *, timeout: float, **kwargs) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            response = client.request(method, url, **kwargs)
    except httpx.TimeoutException as exc:
        raise ProviderTimeout(f"Provider request timed out after {timeout:.0f}s") from exc
    except httpx.HTTPError as exc:
        raise ProviderError(f"Provider network error: {type(exc).__name__}") from exc
    if response.status_code == 401:
        raise ProviderError("Provider rejected the API key (401). Check the key and account.", status=401)
    if response.status_code == 404:
        raise ProviderError("Provider returned 404. Check the model ID and base URL.", status=404)
    if response.status_code == 429:
        raise ProviderRateLimit("Provider is rate limiting requests (429). Wait and retry, or switch model.", status=429)
    if response.status_code >= 400:
        detail = ""
        try:
            body = response.json()
            detail = str(body.get("error", {}).get("message", ""))[:200] if isinstance(body.get("error"), dict) else str(body.get("detail", ""))[:200]
        except Exception:
            detail = response.text[:200]
        raise ProviderError(f"Provider returned HTTP {response.status_code}: {detail}", status=response.status_code)
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderResponseError("Provider returned non-JSON data") from exc
    if not isinstance(payload, dict):
        raise ProviderResponseError("Provider returned an unexpected response shape")
    return payload


def _is_loopback(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1")


class OpenAICompatibleProvider(AIProvider):
    name = "openai_compatible"
    label = "Custom OpenAI-compatible API"
    supports_json_mode = True
    notes = (
        "Sends chat text to the endpoint you configure. If vision is enabled and an image is supplied, "
        "the image is sent too, only after you allow external image sharing. Your provider bills you."
    )

    def __init__(self, settings: dict[str, Any], secrets, timeout: float = 45.0):
        self.base_url = str(settings.get("openai_base_url") or "").rstrip("/")
        parsed = urlparse(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ProviderNotConfigured("Set a valid OpenAI-compatible base URL, for example https://api.openai.com/v1")
        if parsed.scheme != "https" and not _is_loopback(self.base_url):
            raise ProviderNotConfigured("Non-local provider URLs must use HTTPS")
        if parsed.username or parsed.password or parsed.query:
            raise ProviderNotConfigured("The base URL must not contain credentials or query parameters")
        self.is_external = not _is_loopback(self.base_url)
        self.supports_vision = bool(settings.get("openai_supports_vision", True))
        super().__init__(settings, secrets, timeout)

    def _model_name(self) -> str:
        return str(self.settings.get("openai_model") or "").strip()

    def _api_key(self) -> str | None:
        key = self.secrets.get("openai_compatible")
        if not key and not self.is_external:
            return "local-no-key"
        return key

    def _headers(self) -> dict[str, str]:
        key = self._api_key()
        if not key:
            raise ProviderNotConfigured("Set an API key for the custom provider (stored in Keychain or MCB_OPENAI_API_KEY).")
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}

    def chat(self, messages, *, system=None, images=None, json_mode=False, max_tokens=900, temperature=None) -> ProviderChatResult:
        if not self.model:
            raise ProviderNotConfigured("Set a model name for the custom provider.")
        if images and self.supports_vision:
            if self.is_external and not self.settings.get("allow_external_images", False):
                raise ProviderPrivacyError("External image sharing is off. Enable it in AI Providers after reviewing the privacy notice.")
            if not self.is_external and not isinstance(images[0][0], (bytes, bytearray)):
                raise ProviderError("Invalid image payload")
        msgs = messages_with_system(messages, system)
        if images and self.supports_vision:
            blocks: list[dict[str, Any]] = [{"type": "text", "text": msgs[-1]["content"]}]
            for image_bytes, mime in images:
                blocks.append({"type": "image_url", "image_url": {"url": data_url(image_bytes, mime)}})
            msgs[-1] = {"role": "user", "content": blocks}
        elif images:
            # Provider cannot accept images; never silently pretend it saw them.
            raise ProviderError("This provider is configured without vision support. Use local image analysis instead.")
        body: dict[str, Any] = {
            "model": self.model,
            "messages": msgs,
            "stream": False,
            "max_tokens": max_tokens,
            "temperature": 0.3 if temperature is None else temperature,
        }
        if json_mode and self.supports_json_mode:
            body["response_format"] = {"type": "json_object"}
        start = time.perf_counter()
        payload = _request_json(
            "POST", f"{self.base_url}/chat/completions", timeout=self.timeout, headers=self._headers(), json=body
        )
        return ProviderChatResult(
            text=_extract_content(payload),
            provider=self.name,
            model=self.model,
            latency_ms=elapsed_ms(start),
            usage=payload.get("usage", {}) if isinstance(payload.get("usage"), dict) else {},
        )

    def list_models(self) -> list[str]:
        payload = _request_json("GET", f"{self.base_url}/models", timeout=self.timeout, headers=self._headers())
        items = payload.get("data")
        if not isinstance(items, list):
            return [self.model] if self.model else []
        return [str(i["id"]) for i in items if isinstance(i, dict) and "id" in i][:80]

    def health(self) -> dict[str, Any]:
        start = time.perf_counter()
        if not self.model:
            return {"ok": False, "detail": "Model name is not set."}
        try:
            self._headers()
            payload = _request_json("GET", f"{self.base_url}/models", timeout=min(self.timeout, 15.0), headers=self._headers())
            ids = [str(i.get("id")) for i in payload.get("data", []) if isinstance(i, dict)]
            model_known = (not ids) or (self.model in ids)
            return {
                "ok": True,
                "detail": (
                    f"Endpoint reachable. Model '{self.model}' is listed."
                    if model_known
                    else f"Endpoint reachable, but '{self.model}' is not in the model list. Check the model ID."
                ),
                "model_known": model_known,
                "latency_ms": elapsed_ms(start),
            }
        except ProviderError as exc:
            return {"ok": False, "detail": str(exc), "latency_ms": elapsed_ms(start)}


class NvidiaProvider(OpenAICompatibleProvider):
    """NVIDIA NIM hosted API (https://integrate.api.nvidia.com/v1).

    OpenAI-compatible chat completions with a free trial tier from build.nvidia.com.
    This is a cloud API: it needs an internet connection and an NVIDIA API key.
    It is NOT offline. Use Ollama for local/offline models.
    """

    name = "nvidia"
    label = "NVIDIA NIM (build.nvidia.com)"
    notes = (
        "Hosted NVIDIA NIM API at integrate.api.nvidia.com/v1 using an OpenAI-compatible endpoint. "
        "Requires your own NVIDIA API key from build.nvidia.com/settings. This is a cloud service, not offline: "
        "text prompts and project context leave this Mac. Images are sent only if the selected model supports vision "
        "and you enable external image sharing. The free trial tier has rate limits and NVIDIA's trial terms apply."
    )
    supports_json_mode = False  # Not every NIM model accepts response_format; JSON is parsed from text.

    def __init__(self, settings: dict[str, Any], secrets, timeout: float = 45.0):
        self.base_url = NVIDIA_BASE_URL
        self.is_external = True
        self.supports_vision = bool(settings.get("nvidia_supports_vision", True))
        # Skip OpenAICompatibleProvider.__init__ URL checks; this URL is fixed.
        AIProvider.__init__(self, settings, secrets, timeout)

    def _model_name(self) -> str:
        return str(self.settings.get("nvidia_model") or "nvidia/nemotron-3.5-super-vl-120b-a12b").strip()

    def _headers(self) -> dict[str, str]:
        key = self.secrets.get("nvidia")
        if not key:
            raise ProviderNotConfigured(
                "Set your NVIDIA API key (Keychain or NVIDIA_API_KEY). Generate one at build.nvidia.com/settings."
            )
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}

    def chat(self, messages, *, system=None, images=None, json_mode=False, max_tokens=900, temperature=None) -> ProviderChatResult:
        if images and not self.supports_vision:
            raise ProviderError(
                "The selected NVIDIA model is configured as text-only. No image was sent. "
                "Enable vision for a vision-capable model or use local image analysis."
            )
        return super().chat(
            messages, system=system, images=images, json_mode=json_mode, max_tokens=max_tokens, temperature=temperature
        )

    def list_models(self) -> list[str]:
        try:
            models = super().list_models()
            fallback = [m for m in NVIDIA_MODELS if m not in models]
            return models + fallback
        except ProviderError:
            raise

    def health(self) -> dict[str, Any]:
        if not self.secrets.get("nvidia"):
            return {"ok": False, "detail": "API key not set. Generate a free key at build.nvidia.com/settings."}
        return super().health()


class FreebuffProvider(OpenAICompatibleProvider):
    """Official Freebuff API (https://api.freebuff.page/v1). Text chat only.

    The public docs (checked 2026-12-17) document /chat/completions, /models and /health,
    but do not document image input. This provider therefore never sends images.
    """

    name = "freebuff"
    label = "Freebuff API (official, text chat)"
    notes = (
        "Official Freebuff API at api.freebuff.page/v1 using an OpenAI-compatible endpoint. "
        "Requires your own fb-free key from freebuff.com/account/api. The docs do not document image input, "
        "so this app sends text only and uses local color analysis for reference images. "
        "Usage is governed by your Freebuff key's allowance and limits; no desktop model pool is used."
    )

    def __init__(self, settings: dict[str, Any], secrets, timeout: float = 45.0):
        self.base_url = FREEBUFF_BASE_URL
        self.is_external = True
        self.supports_vision = False
        # Skip OpenAICompatibleProvider.__init__ URL checks; this URL is fixed.
        AIProvider.__init__(self, settings, secrets, timeout)

    def _model_name(self) -> str:
        return str(self.settings.get("freebuff_model") or "deepseek/deepseek-v4-flash-fast").strip()

    def _headers(self) -> dict[str, str]:
        key = self.secrets.get("freebuff")
        if not key:
            raise ProviderNotConfigured("Set your Freebuff API key (Keychain or FREEBUFF_API_KEY). Get one at freebuff.com/account/api.")
        return {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}

    def chat(self, messages, *, system=None, images=None, json_mode=False, max_tokens=900, temperature=None) -> ProviderChatResult:
        if images:
            raise ProviderError(
                "The official Freebuff API docs do not document image input. No image was sent. "
                "Use local image analysis or a vision-capable provider instead."
            )
        return super().chat(
            messages, system=system, images=None, json_mode=json_mode, max_tokens=max_tokens, temperature=temperature
        )

    def list_models(self) -> list[str]:
        try:
            models = super().list_models()
            fallback = [m for m in FREEBUFF_MODELS if m not in models]
            return models + fallback
        except ProviderError:
            raise

    def health(self) -> dict[str, Any]:
        if not self.secrets.get("freebuff"):
            return {"ok": False, "detail": "API key not set. Create a key at freebuff.com/account/api."}
        return super().health()
