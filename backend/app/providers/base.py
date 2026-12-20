"""Provider abstraction. AI output is text and JSON only; it never runs GUI calls."""
from __future__ import annotations

import base64
import json
import time
from abc import ABC, abstractmethod
from typing import Any, ClassVar

from ..models import ProviderChatResult


class ProviderError(Exception):
    code = "provider_error"

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


class ProviderNotConfigured(ProviderError):
    code = "provider_not_configured"


class ProviderTimeout(ProviderError):
    code = "provider_timeout"


class ProviderPrivacyError(ProviderError):
    code = "provider_privacy_blocked"


class ProviderRateLimit(ProviderError):
    code = "provider_rate_limited"


class ProviderResponseError(ProviderError):
    code = "provider_bad_response"


class AIProvider(ABC):
    name: ClassVar[str]
    label: ClassVar[str]
    is_external: ClassVar[bool] = False
    supports_vision: ClassVar[bool] = False
    notes: ClassVar[str] = ""

    def __init__(self, settings: dict[str, Any], secrets, timeout: float = 45.0):
        self.settings = settings
        self.secrets = secrets
        self.timeout = timeout
        self.model = self._model_name()

    @abstractmethod
    def _model_name(self) -> str: ...

    @abstractmethod
    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        system: str | None = None,
        images: list[tuple[bytes, str]] | None = None,
        json_mode: bool = False,
        max_tokens: int = 900,
        temperature: float | None = None,
    ) -> ProviderChatResult: ...

    @abstractmethod
    def health(self) -> dict[str, Any]: ...

    def list_models(self) -> list[str]:
        return [self.model] if self.model else []

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.name,
            "label": self.label,
            "model": self.model,
            "supports_vision": self.supports_vision,
            "is_external": self.is_external,
            "notes": self.notes,
        }


def data_url(image: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"


def b64(image: bytes) -> str:
    return base64.b64encode(image).decode("ascii")


def messages_with_system(messages: list[dict[str, str]], system: str | None) -> list[dict[str, str]]:
    out = [dict(m) for m in messages if m.get("role") in ("user", "assistant")]
    # The system prompt is always ours, never supplied by a model.
    if system:
        out = [{"role": "system", "content": system}] + out
    if not out or out[-1]["role"] != "user":
        raise ProviderError("A user message is required")
    return out


def parse_json_object(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    decoder = json.JSONDecoder()
    for index, char in enumerate(cleaned):
        if char == "{":
            try:
                obj, _ = decoder.raw_decode(cleaned[index:])
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                continue
    raise ProviderResponseError("The provider did not return a valid JSON object")


def elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
