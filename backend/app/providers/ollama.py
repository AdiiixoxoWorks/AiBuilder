"""Local Ollama provider. Only loopback endpoints are accepted."""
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
    ProviderResponseError,
    ProviderTimeout,
    b64,
    elapsed_ms,
    messages_with_system,
)


class OllamaProvider(AIProvider):
    name = "ollama"
    label = "Ollama (local)"
    is_external = False
    notes = (
        "Runs against a local Ollama server at 127.0.0.1:11434 only. No data leaves this computer. "
        "Vision is used only if you configure a vision-capable model (for example qwen2.5vl:7b or qwen3-vl:8b) "
        "and keep vision support enabled. Model download size and speed depend on your Mac."
    )

    def __init__(self, settings: dict[str, Any], secrets, timeout: float = 45.0):
        base = str(settings.get("ollama_base_url") or "http://127.0.0.1:11434").rstrip("/")
        parsed = urlparse(base)
        if parsed.scheme != "http" or (parsed.hostname or "").lower() not in ("127.0.0.1", "localhost", "::1"):
            raise ProviderNotConfigured("Ollama provider only accepts a local http://127.0.0.1 or http://localhost URL")
        if parsed.username or parsed.password or parsed.query:
            raise ProviderNotConfigured("The Ollama URL must not contain credentials or query parameters")
        self.base_url = base
        self.supports_vision = bool(settings.get("ollama_supports_vision", True))
        super().__init__(settings, secrets, timeout)

    def _model_name(self) -> str:
        return str(self.settings.get("ollama_model") or "qwen2.5vl:7b").strip()

    def chat(self, messages, *, system=None, images=None, json_mode=False, max_tokens=900, temperature=None) -> ProviderChatResult:
        msgs = messages_with_system(messages, system)
        if images:
            if not self.supports_vision:
                raise ProviderError("Ollama vision is disabled in provider settings. Enable it only for a vision-capable model.")
            msgs[-1] = {**msgs[-1], "images": [b64(img) for img, _mime in images]}
        body: dict[str, Any] = {
            "model": self.model,
            "messages": msgs,
            "stream": False,
            "options": {
                "temperature": 0.3 if temperature is None else temperature,
                "num_predict": max_tokens,
            },
        }
        if json_mode:
            body["format"] = "json"
        start = time.perf_counter()
        try:
            with httpx.Client(timeout=self.timeout, trust_env=False) as client:
                response = client.post(f"{self.base_url}/api/chat", json=body)
        except httpx.TimeoutException as exc:
            raise ProviderTimeout(f"Ollama did not answer within {self.timeout:.0f}s") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("Could not reach Ollama at 127.0.0.1. Is `ollama serve` running?") from exc
        if response.status_code == 404:
            raise ProviderError(f"Ollama model '{self.model}' was not found. Run `ollama pull {self.model}` first.", status=404)
        if response.status_code >= 400:
            raise ProviderError(f"Ollama returned HTTP {response.status_code}: {response.text[:200]}", status=response.status_code)
        try:
            payload = response.json()
            text = str(payload["message"]["content"]).strip()
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderResponseError("Ollama returned an unexpected response") from exc
        return ProviderChatResult(
            text=text,
            provider=self.name,
            model=self.model,
            latency_ms=elapsed_ms(start),
            usage={
                "prompt_eval_count": payload.get("prompt_eval_count"),
                "eval_count": payload.get("eval_count"),
            },
        )

    def list_models(self) -> list[str]:
        try:
            with httpx.Client(timeout=min(self.timeout, 8.0), trust_env=False) as client:
                response = client.get(f"{self.base_url}/api/tags")
            response.raise_for_status()
            return [str(m["name"]) for m in response.json().get("models", []) if isinstance(m, dict) and "name" in m]
        except httpx.HTTPError as exc:
            raise ProviderError("Could not reach Ollama at 127.0.0.1. Is `ollama serve` running?") from exc

    def health(self) -> dict[str, Any]:
        start = time.perf_counter()
        try:
            models = self.list_models()
            found = any(m == self.model or m.split(":")[0] == self.model for m in models)
            return {
                "ok": found,
                "detail": (
                    f"Ollama reachable. Model '{self.model}' is installed."
                    if found
                    else f"Ollama is running, but model '{self.model}' is not installed. Run `ollama pull {self.model}`."
                ),
                "models": models[:30],
                "latency_ms": elapsed_ms(start),
            }
        except ProviderError as exc:
            return {"ok": False, "detail": str(exc), "latency_ms": elapsed_ms(start)}
