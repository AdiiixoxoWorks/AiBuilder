"""Provider settings and construction. Secrets never leave the backend."""
from __future__ import annotations

import copy
from typing import Any

from ..db import Database
from ..models import ProviderChatResult, ProviderSettingsUpdate
from ..util import now_iso
from .base import (
    AIProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderPrivacyError,
    ProviderResponseError,
    ProviderTimeout,
    parse_json_object,
)
from .mock import MockProvider
from .ollama import OllamaProvider
from .openai_compat import (
    FREEBUFF_BASE_URL,
    FREEBUFF_MODELS,
    NVIDIA_BASE_URL,
    NVIDIA_MODELS,
    FreebuffProvider,
    NvidiaProvider,
    OpenAICompatibleProvider,
)

DEFAULT_PROVIDER_SETTINGS: dict[str, Any] = {
    "active_provider": "nvidia",
    "freebuff_model": "deepseek/deepseek-v4-flash-fast",
    "nvidia_model": "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia_supports_vision": True,
    "ollama_model": "qwen2.5vl:7b",
    "ollama_base_url": "http://127.0.0.1:11434",
    "ollama_supports_vision": True,
    "openai_model": "",
    "openai_base_url": "https://api.openai.com/v1",
    "openai_supports_vision": True,
    "allow_external_images": False,
    "temperature": 0.3,
    "timeout_seconds": 45.0,
}

PROVIDER_CLASSES: dict[str, type[AIProvider]] = {
    "mock": MockProvider,
    "freebuff": FreebuffProvider,
    "nvidia": NvidiaProvider,
    "ollama": OllamaProvider,
    "openai_compatible": OpenAICompatibleProvider,
}

PROVIDER_CATALOG = [
    {
        "id": "mock",
        "label": "Mock (local rules)",
        "tag": "FREE / NO NETWORK",
        "external": False,
        "vision": False,
        "summary": "Deterministic local assistant rules. For development, demos and tests. No model is called.",
    },
    {
        "id": "freebuff",
        "label": "Freebuff API (official)",
        "tag": "OFFICIAL API / TEXT CHAT",
        "external": True,
        "vision": False,
        "summary": (
            "Official OpenAI-compatible endpoint at api.freebuff.page/v1 with your own fb-free API key. "
            "Docs checked 2026-12-17 document text chat, models and health only. This app sends no images to it. "
            "Usage follows your Freebuff API key's allowance and limits. Your desktop Freebuff model pool is not used."
        ),
        "base_url": FREEBUFF_BASE_URL,
        "models": FREEBUFF_MODELS,
        "key_url": "https://freebuff.com/account/api",
        "env_key": "FREEBUFF_API_KEY",
    },
    {
        "id": "nvidia",
        "label": "NVIDIA NIM (build.nvidia.com)",
        "tag": "FREE TIER / CLOUD API",
        "external": True,
        "vision": True,
        "summary": (
            "Hosted NVIDIA NIM API at integrate.api.nvidia.com/v1 with a free trial tier and your own NVIDIA API key. "
            "OpenAI-compatible chat completions. This is a cloud service, not offline: it needs internet. "
            "Some models accept images; image sharing stays off until you enable it. Rate limits and NVIDIA's trial terms apply."
        ),
        "base_url": NVIDIA_BASE_URL,
        "models": NVIDIA_MODELS,
        "key_url": "https://build.nvidia.com/settings",
        "env_key": "NVIDIA_API_KEY",
    },
    {
        "id": "ollama",
        "label": "Ollama (local)",
        "tag": "LOCAL / OPTIONAL VISION",
        "external": False,
        "vision": True,
        "summary": (
            "Local Ollama server on 127.0.0.1 only. Use a vision model such as qwen2.5vl:7b for screenshot and "
            "reference-image interpretation. Model downloads are several GB and never leave this Mac."
        ),
        "base_url": "http://127.0.0.1:11434",
        "models": ["qwen2.5vl:7b", "qwen3-vl:8b", "llama3.2-vision:latest"],
        "env_key": None,
    },
    {
        "id": "openai_compatible",
        "label": "Custom OpenAI-compatible API",
        "tag": "EXTERNAL / YOU PAY",
        "external": True,
        "vision": True,
        "summary": (
            "Any HTTPS OpenAI-compatible endpoint. Text and optional images are sent to that provider, and its "
            "pricing and privacy terms apply. Image sharing stays off until you enable it. Local HTTP endpoints "
            "(for example LM Studio) are also accepted."
        ),
        "base_url": "https://api.openai.com/v1",
        "models": [],
        "env_key": "MCB_OPENAI_API_KEY",
    },
]


class ProviderRegistry:
    def __init__(self, db: Database, secrets, config=None):
        self.db = db
        self.secrets = secrets
        self.config = config

    def settings(self) -> dict[str, Any]:
        stored = self.db.get_setting("provider_settings", {}) or {}
        merged = {**DEFAULT_PROVIDER_SETTINGS, **stored}
        return merged

    def save_settings(self, settings: dict[str, Any]) -> None:
        # Only known keys; keys are never put here.
        allowed = set(DEFAULT_PROVIDER_SETTINGS.keys())
        clean = {k: v for k, v in settings.items() if k in allowed}
        self.db.set_setting("provider_settings", clean)

    def update(self, patch: ProviderSettingsUpdate) -> dict[str, Any]:
        data = patch.model_dump(exclude_unset=True, exclude_none=True)
        settings = self.settings()
        if "api_key" in data:
            key = data.pop("api_key")
            provider = {
                "freebuff": "freebuff",
                "nvidia": "nvidia",
                "ollama": None,
                "openai_compatible": "openai_compatible",
                "mock": None,
            }.get(settings.get("active_provider"))
            if provider and key:
                self.secrets.set(provider, key)
            elif key and settings.get("active_provider") in ("freebuff", "nvidia", "openai_compatible"):
                self.secrets.set(settings["active_provider"], key)
        if data.pop("deny_external_images", False):
            data["allow_external_images"] = False
        # If external images are being enabled, require explicit true from the request.
        for key, value in data.items():
            if key in ("openai_base_url", "ollama_base_url") and isinstance(value, str):
                value = value.strip().rstrip("/")
            settings[key] = value
        self.save_settings(settings)
        return self.public_settings()

    def public_settings(self) -> dict[str, Any]:
        s = self.settings()
        active = s["active_provider"]
        provider = self.get_provider_or_none(s)
        public = {
            "active_provider": active,
            "active_label": provider.label if provider else self._catalog_label(active),
            "active_model": provider.model if provider else self._configured_model(active, s),
            "supports_vision": getattr(provider, "supports_vision", False) if provider else False,
            "is_external": getattr(provider, "is_external", False) if provider else False,
            "allow_external_images": bool(s.get("allow_external_images", False)),
            "temperature": s.get("temperature", 0.3),
            "timeout_seconds": s.get("timeout_seconds", 45.0),
            "freebuff_model": s.get("freebuff_model"),
            "nvidia_model": s.get("nvidia_model"),
            "nvidia_supports_vision": s.get("nvidia_supports_vision"),
            "ollama_model": s.get("ollama_model"),
            "ollama_base_url": s.get("ollama_base_url"),
            "ollama_supports_vision": s.get("ollama_supports_vision"),
            "openai_model": s.get("openai_model"),
            "openai_base_url": s.get("openai_base_url"),
            "openai_supports_vision": s.get("openai_supports_vision"),
            "freebuff_base_url": FREEBUFF_BASE_URL,
            "freebuff_models": FREEBUFF_MODELS,
            "nvidia_base_url": NVIDIA_BASE_URL,
            "nvidia_models": NVIDIA_MODELS,
            "keys": {
                "freebuff": self.secrets.status("freebuff"),
                "nvidia": self.secrets.status("nvidia"),
                "openai_compatible": self.secrets.status("openai_compatible"),
            },
            "catalog": PROVIDER_CATALOG,
        }
        return public

    @staticmethod
    def _catalog_label(provider_id: str) -> str:
        return next((c["label"] for c in PROVIDER_CATALOG if c["id"] == provider_id), provider_id)

    @staticmethod
    def _configured_model(provider_id: str, settings: dict[str, Any]) -> str:
        return {
            "mock": "mock-builder-rules-v1",
            "freebuff": settings.get("freebuff_model", ""),
            "nvidia": settings.get("nvidia_model", ""),
            "ollama": settings.get("ollama_model", ""),
            "openai_compatible": settings.get("openai_model", ""),
        }.get(provider_id, "")

    def get_provider(self, settings: dict[str, Any] | None = None) -> AIProvider:
        s = settings or self.settings()
        provider_id = s.get("active_provider", "mock")
        cls = PROVIDER_CLASSES.get(provider_id)
        if cls is None:
            raise ProviderNotConfigured(f"Unknown provider '{provider_id}'")
        timeout = float(s.get("timeout_seconds", 45.0) or 45.0)
        return cls(s, self.secrets, timeout)

    def get_provider_or_none(self, settings: dict[str, Any] | None = None) -> AIProvider | None:
        try:
            return self.get_provider(settings)
        except ProviderError:
            return None

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        system: str | None = None,
        images: list[tuple[bytes, str]] | None = None,
        json_mode: bool = False,
        max_tokens: int = 900,
        temperature: float | None = None,
    ) -> ProviderChatResult:
        provider = self.get_provider()
        settings = self.settings()
        if temperature is None:
            temperature = float(settings.get("temperature", 0.3) or 0.0)
        # Only pass images to providers that declare vision support. External consent is checked here too.
        send_images = None
        if images and provider.supports_vision:
            if provider.is_external and not settings.get("allow_external_images", False):
                raise ProviderPrivacyError(
                    "External image sharing is disabled. Enable it in AI Providers only if you accept that "
                    "uploaded reference images or Minecraft screenshots will be sent to that provider."
                )
            send_images = images
        return provider.chat(
            messages,
            system=system,
            images=send_images,
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    def complete_json(
        self,
        messages: list[dict[str, str]],
        *,
        system: str | None = None,
        images: list[tuple[bytes, str]] | None = None,
        max_tokens: int = 900,
    ) -> tuple[dict[str, Any], ProviderChatResult]:
        result = self.complete(messages, system=system, images=images, json_mode=True, max_tokens=max_tokens, temperature=0.15)
        return parse_json_object(result.text), result

    def test(self, provider_id: str | None = None) -> dict[str, Any]:
        settings = copy.deepcopy(self.settings())
        if provider_id:
            # Test a specific configured provider without activating it.
            if provider_id not in PROVIDER_CLASSES:
                return {"ok": False, "detail": "Unknown provider", "provider": provider_id}
            settings["active_provider"] = provider_id
        try:
            provider = self.get_provider(settings)
        except ProviderError as exc:
            return {"ok": False, "detail": str(exc), "provider": settings.get("active_provider"), "code": exc.code}
        try:
            health = provider.health()
        except ProviderError as exc:
            health = {"ok": False, "detail": str(exc)}
        return {**health, "provider": provider.name, "label": provider.label, "model": provider.model}
