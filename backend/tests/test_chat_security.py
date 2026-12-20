"""Chat/voice safety, provider secret handling and log redaction tests."""
from __future__ import annotations

from conftest import create_project


def _chat(client, pid, message, **extra):
    r = client.post(f"/api/v1/projects/{pid}/chat", json={"message": message, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_chat_cannot_approve_plan(paired):
    project = create_project(paired)
    pid = project["id"]
    assert paired.post(f"/api/v1/projects/{pid}/plan/generate").status_code == 200
    res = _chat(paired, pid, "approve the plan")
    assert "can't approve" in res["reply"].lower() or "cannot approve" in res["reply"].lower()
    plan = paired.get(f"/api/v1/projects/{pid}").json()["plan"]
    assert plan["status"] == "draft"


def test_low_confidence_voice_asks_for_clarification(paired):
    project = create_project(paired)
    pid = project["id"]
    res = _chat(paired, pid, "pause and wait", source="voice", confidence=0.2)
    assert res.get("requires_clarification") is True
    assert "misheard" in res["reply"].lower() or "repeat" in res["reply"].lower()


def test_chat_stop_command_latches_emergency_stop(paired):
    project = create_project(paired)
    pid = project["id"]
    res = _chat(paired, pid, "stop")
    assert "stop" in res["reply"].lower()
    st = paired.get("/api/v1/controller/status").json()
    assert st["state"] == "stopped"
    assert st["held_inputs"] == {"keys": [], "buttons": []}
    assert paired.post("/api/v1/controller/reset-stop").status_code == 200


def test_chat_stop_speaking_does_not_stop_automation(paired):
    project = create_project(paired)
    pid = project["id"]
    res = _chat(paired, pid, "stop speaking")
    assert "audio" in res["reply"].lower()
    assert paired.get("/api/v1/controller/status").json()["state"] == "idle"


def test_chat_materials_and_revision(paired):
    project = create_project(paired)
    pid = project["id"]
    plan = paired.post(f"/api/v1/projects/{pid}/plan/generate").json()["plan"]
    res = _chat(paired, pid, "Show the materials I still need")
    assert res["reply"]
    res2 = _chat(paired, pid, "Make the roof taller and add more windows")
    assert res2["reply"]
    new_plan = paired.get(f"/api/v1/projects/{pid}").json()["plan"]
    assert new_plan["version"] >= plan["version"]


def test_provider_api_key_never_returned_or_logged(paired):
    secret = "sk-test-SUPERSECRET-1234567890"
    r = paired.patch("/api/v1/providers", json={"active_provider": "openai_compatible", "openai_base_url": "http://127.0.0.1:9/v1", "openai_model": "test-model"})
    assert r.status_code == 200, r.text
    r = paired.patch("/api/v1/providers", json={"api_key": secret})
    assert r.status_code == 200, r.text
    body = r.text
    assert secret not in body
    prov = paired.get("/api/v1/providers").json()["provider"]
    assert secret not in str(prov)
    logs = paired.get("/api/v1/logs?limit=500").json()["logs"]
    assert secret not in str(logs)
    export = paired.get("/api/v1/logs/export?format=txt")
    assert secret not in export.text
    # Switch back to local mock so no test ever calls an external service.
    paired.patch("/api/v1/providers", json={"active_provider": "mock"})


def test_log_redaction_of_secret_patterns(paired):
    project = create_project(paired)
    pid = project["id"]
    _chat(paired, pid, "my key is sk-abcdefghijklmnopqrstuvwxyz123456")
    logs = paired.get(f"/api/v1/logs?project_id={pid}&limit=200").json()["logs"]
    blob = str(logs)
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in blob


def test_settings_validation_and_calibration_bounds(paired):
    r = paired.patch("/api/v1/settings", json={"voice_rate": 9.0})
    assert r.status_code == 422
    bad = paired.put("/api/v1/settings/calibration", json={"name": "creative_search", "x": 1.5, "y": 0.2})
    assert bad.status_code == 400
    bad_name = paired.put("/api/v1/settings/calibration", json={"name": "other", "x": 0.5, "y": 0.5})
    assert bad_name.status_code == 400
    ok = paired.patch("/api/v1/settings", json={"conversation_mode": "quiet", "voice_muted": True})
    assert ok.status_code == 200
    assert ok.json()["general"]["conversation_mode"] == "quiet"
    assert ok.json()["general"]["voice_muted"] is True
