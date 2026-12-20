"""NVIDIA NIM provider tests (no network calls)."""
from __future__ import annotations

import pytest

from app.providers import openai_compat
from app.providers.base import ProviderError, ProviderNotConfigured, ProviderPrivacyError
from app.providers.openai_compat import NVIDIA_BASE_URL, NVIDIA_MODELS, NvidiaProvider

from conftest import create_project


class FakeSecrets:
    def __init__(self, key: str | None = "nvapi-test-key"):
        self.key = key
        self.store: dict[str, str] = {}

    def get(self, provider: str):
        if provider == "nvidia":
            return self.store.get("nvidia", self.key)
        return None

    def set(self, provider: str, value: str):
        self.store[provider] = value

    def status(self, provider: str):
        return {"env": False, "keychain": bool(self.get(provider))}


def _provider(**settings):
    base = {"nvidia_model": "nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia_supports_vision": True, "allow_external_images": False}
    base.update(settings)
    return NvidiaProvider(base, FakeSecrets())


def test_nvidia_provider_defaults_and_headers():
    p = _provider()
    assert p.base_url == NVIDIA_BASE_URL == "https://integrate.api.nvidia.com/v1"
    assert p.is_external is True
    assert p.supports_vision is True
    assert p.model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert p._headers()["Authorization"] == "Bearer nvapi-test-key"
    assert "nvidia/nemotron-3-ultra-550b-a55b" in NVIDIA_MODELS


def test_nvidia_missing_key_is_reported_without_network():
    p = NvidiaProvider({"nvidia_model": "nvidia/nemotron-3.5-lightning-30b-a3b"}, FakeSecrets(key=None))
    health = p.health()
    assert health["ok"] is False
    assert "API key not set" in health["detail"]
    with pytest.raises(ProviderNotConfigured):
        p.chat([{"role": "user", "content": "hello"}])


def test_nvidia_text_only_rejects_images():
    p = _provider(nvidia_supports_vision=False)
    with pytest.raises(ProviderError) as exc:
        p.chat([{"role": "user", "content": "look"}], images=[(b"img", "image/png")])
    assert "text-only" in str(exc.value)


def test_nvidia_external_images_blocked_until_enabled():
    p = _provider(nvidia_supports_vision=True, allow_external_images=False)
    with pytest.raises(ProviderPrivacyError):
        p.chat([{"role": "user", "content": "look"}], images=[(b"img", "image/png")])


def test_nvidia_chat_body_omits_response_format_and_sends_images_when_allowed(monkeypatch):
    captured: dict = {}

    def fake_request_json(method, url, *, timeout, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["json"] = kwargs.get("json")
        captured["headers"] = kwargs.get("headers")
        return {"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 3}}

    monkeypatch.setattr(openai_compat, "_request_json", fake_request_json)
    p = _provider(nvidia_supports_vision=True, allow_external_images=True)
    result = p.chat(
        [{"role": "user", "content": "make a plan"}],
        system="Return JSON",
        images=[(b"img", "image/png")],
        json_mode=True,
        max_tokens=123,
    )
    assert result.text == "ok"
    assert captured["url"] == f"{NVIDIA_BASE_URL}/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer nvapi-test-key"
    body = captured["json"]
    assert body["model"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert "response_format" not in body
    assert body["max_tokens"] == 123
    content = body["messages"][-1]["content"]
    assert isinstance(content, list)
    assert content[0]["type"] == "text"
    assert content[1]["type"] == "image_url"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_nvidia_catalog_and_settings_api(paired, app):
    prov = paired.get("/api/v1/providers").json()["provider"]
    entry = next(c for c in prov["catalog"] if c["id"] == "nvidia")
    assert entry["base_url"] == NVIDIA_BASE_URL
    assert entry["external"] is True
    assert entry["env_key"] == "NVIDIA_API_KEY"
    assert "nvidia/nemotron-3.5-super-vl-120b-a12b" in prov["nvidia_models"]
    assert "nvidia" in prov["keys"]

    r = paired.patch(
        "/api/v1/providers",
        json={
            "active_provider": "nvidia",
            "nvidia_model": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "nvidia_supports_vision": False,
            "allow_external_images": False,
        },
    )
    assert r.status_code == 200, r.text
    p = r.json()["provider"]
    assert p["active_provider"] == "nvidia"
    assert p["active_model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"
    assert p["is_external"] is True
    assert p["supports_vision"] is False
    assert p["nvidia_supports_vision"] is False

    # Restore the local mock provider so no other test calls an external service.
    paired.patch("/api/v1/providers", json={"active_provider": "mock"})


def test_nvidia_api_key_is_stored_but_never_returned_or_logged(paired, app):
    fake = FakeSecrets(key=None)
    app.state.providers.secrets = fake
    secret = "nvapi-TESTSECRET-1234567890"
    paired.patch("/api/v1/providers", json={"active_provider": "nvidia"})
    r = paired.patch("/api/v1/providers", json={"api_key": secret})
    assert r.status_code == 200, r.text
    assert fake.store.get("nvidia") == secret
    assert secret not in r.text
    prov = paired.get("/api/v1/providers").json()["provider"]
    assert secret not in str(prov)
    assert prov["keys"]["nvidia"]["keychain"] is True
    logs = paired.get("/api/v1/logs?limit=500").json()["logs"]
    assert secret not in str(logs)
    export = paired.get("/api/v1/logs/export?format=txt")
    assert secret not in export.text
    paired.patch("/api/v1/providers", json={"active_provider": "mock"})


def test_nvidia_provider_test_without_key_does_not_call_network(paired, app):
    app.state.providers.secrets = FakeSecrets(key=None)
    r = paired.post("/api/v1/providers/test", json={"provider_id": "nvidia"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False
    assert "API key not set" in body["detail"]
