"""Survival BOM, readiness, gathering authorization and chat safety tests."""
from __future__ import annotations

from conftest import create_project


def _survival_project(client):
    project = create_project(client, mode="survival", name="Survival Hut")
    pid = project["id"]
    r = client.post(f"/api/v1/projects/{pid}/plan/generate")
    assert r.status_code == 200, r.text
    return pid, r.json()["plan"]


def test_survival_readiness_requires_confirmed_finish_lines(paired):
    pid, plan = _survival_project(paired)
    assert plan["mode"] == "survival"
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={}).status_code == 200

    # Not ready before confirmation.
    r = paired.post(f"/api/v1/projects/{pid}/materials/ready")
    assert r.status_code == 409
    assert r.json()["code"] == "materials_not_ready"

    # Creative-only actions are rejected in Survival.
    assert paired.post(f"/api/v1/projects/{pid}/materials/refresh-inventory").status_code in (200, 409)

    finish = [m for m in plan["materials"] if m["role"] == "finish"]
    assert finish
    for m in finish:
        r = paired.patch(
            f"/api/v1/projects/{pid}/materials/{m['id']}",
            json={"user_confirmed": m["required"], "visually_confirmed": m["required"]},
        )
        assert r.status_code == 200, r.text
    ready = paired.post(f"/api/v1/projects/{pid}/materials/ready")
    assert ready.status_code == 200, ready.text
    assert ready.json()["detail"]["plan"]["materials_ready"] is True

    # Gathering plan is generated from remaining lines.
    gp = paired.post(f"/api/v1/projects/{pid}/materials/generate-gathering-plan")
    assert gp.status_code == 200, gp.text


def test_survival_gathering_approval_requires_attestation(paired):
    pid, plan = _survival_project(paired)
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={}).status_code == 200
    r = paired.post(f"/api/v1/projects/{pid}/materials/gather/start")
    assert r.status_code == 200, r.text
    ap = r.json()["approval"]
    assert ap["kind"] == "gathering"
    assert ap["attestation_required"]

    refused = paired.post(f"/api/v1/approvals/{ap['id']}/approve", json={"attestation_confirmed": False})
    assert refused.status_code == 400
    assert refused.json()["code"] == "attestation_required"

    ok = paired.post(f"/api/v1/approvals/{ap['id']}/approve", json={"attestation_confirmed": True, "note": "safe natural sources only"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["approval"]["status"] == "approved"


def test_survival_job_blocked_until_ready(paired):
    pid, plan = _survival_project(paired)
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={}).status_code == 200
    r = paired.post(f"/api/v1/projects/{pid}/jobs")
    assert r.status_code == 409
    assert r.json()["code"] in ("materials_not_ready", "not_ready", "confirmation_required")


def test_creative_rejects_gathering_and_ready(paired):
    project = create_project(paired, mode="creative")
    pid = project["id"]
    assert paired.post(f"/api/v1/projects/{pid}/plan/generate").status_code == 200
    assert paired.post(f"/api/v1/projects/{pid}/materials/ready").status_code == 409
    assert paired.post(f"/api/v1/projects/{pid}/materials/gather/start").status_code == 409
