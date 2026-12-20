"""Deterministic local mock provider for development and automated tests."""
from __future__ import annotations

from typing import Any

from ..models import ProviderChatResult
from .base import AIProvider, elapsed_ms


class MockProvider(AIProvider):
    name = "mock"
    label = "Mock (local rules)"
    is_external = False
    supports_vision = False
    notes = (
        "Deterministic local rule engine. It is clearly labelled Mock in the UI. "
        "It makes no network calls and is used for development, demos and tests."
    )

    def _model_name(self) -> str:
        return "mock-builder-rules-v1"

    def chat(
        self,
        messages,
        *,
        system: str | None = None,
        images=None,
        json_mode: bool = False,
        max_tokens: int = 900,
        temperature: float | None = None,
    ) -> ProviderChatResult:
        start = __import__("time").perf_counter()
        last = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
        if json_mode:
            text = '{"visible_details": [], "inferred_details": [], "palette_suggestions": [], "style": "", "confidence": 0.0, "notes": "Mock provider does not perform vision."}'
        else:
            text = (
                "This is the local Mock provider. It does not call a language model. "
                "Project actions are handled by the app's rule-based assistant."
            )
        return ProviderChatResult(
            text=text,
            provider=self.name,
            model=self.model,
            latency_ms=elapsed_ms(start),
            usage={"mock": True, "input_chars": len(last)},
        )

    def health(self) -> dict[str, Any]:
        return {"ok": True, "detail": "Mock provider is always available. No model is called."}

    def list_models(self) -> list[str]:
        return [self.model]
