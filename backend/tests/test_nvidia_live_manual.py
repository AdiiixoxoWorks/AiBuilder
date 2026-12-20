"""Manual live NVIDIA NIM integration test.

This test never runs in normal CI. It makes a real, small request to the configured
NVIDIA endpoint only when the operator opts in:

    RUN_NVIDIA_LIVE=1 NVIDIA_API_KEY=... ../.venv/bin/python -m pytest tests/test_nvidia_live_manual.py -q -s

The API key is read from the environment and is never written to logs or disk.
"""
from __future__ import annotations

import os

import pytest

from app.providers.base import ProviderError
from app.providers.openai_compat import NVIDIA_BASE_URL, NvidiaProvider


class _EnvSecrets:
    def get(self, provider: str):
        if provider == "nvidia":
            return os.environ.get("NVIDIA_API_KEY") or None
        return None

    def set(self, provider: str, value: str):  # pragma: no cover - manual test helper
        raise RuntimeError("Live test does not store credentials")

    def status(self, provider: str):
        return {"env": bool(self.get(provider)), "keychain": False}


@pytest.mark.skipif(
    os.environ.get("RUN_NVIDIA_LIVE") != "1" or not os.environ.get("NVIDIA_API_KEY"),
    reason="Manual live test: set RUN_NVIDIA_LIVE=1 and NVIDIA_API_KEY to call the real provider.",
)
def test_real_nvidia_chat_and_blueprint_proposal():
    from app.blueprint import propose_with_provider

    settings = {
        "nvidia_model": os.environ.get("NVIDIA_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
        "nvidia_supports_vision": True,
        "allow_external_images": False,
        "timeout_seconds": 45.0,
    }
    provider = NvidiaProvider(settings, _EnvSecrets())
    assert provider.base_url == NVIDIA_BASE_URL
    health = provider.health()
    assert health["ok"] is True, health
    result = provider.chat(
        [{"role": "user", "content": "Reply with the single word: ready"}],
        max_tokens=16,
    )
    assert result.text.strip(), "expected a non-empty reply from the real provider"

    class _Registry:
        def get_provider(self):
            return provider

        def complete_json(self, messages, *, system=None, images=None, max_tokens=900):
            from app.providers.base import parse_json_object

            res = provider.chat(messages, system=system, images=images, json_mode=True, max_tokens=max_tokens, temperature=0.15)
            return parse_json_object(res.text), res

    proposal, meta = propose_with_provider(
        _Registry(),
        prompt="A small timber cabin with a stone foundation and window",
        dimensions={"width": 5, "height": 4, "depth": 5},
        palette=["cobblestone", "oak_planks", "oak_log", "dark_oak_stairs", "glass", "torch"],
    )
    assert meta["provider"] == "nvidia"
    assert proposal["variant"] in {"japanese", "castle", "cabin", "modern", "house"}
    assert proposal["confidence"] >= 0.0
