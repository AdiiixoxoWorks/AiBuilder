"""Planner, approval fingerprint, revisions and material ledger tests."""
from __future__ import annotations

from app.models import Plan

from conftest import create_project


def _generate(client, pid):
    r = client.post(f"/api/v1/projects/{pid}/plan/generate")
    assert r.status_code == 200, r.text
    return r.json()["plan"]


def test_plan_generation_structure_and_fingerprint(paired):
    project = create_project(paired)
    plan = _generate(paired, project["id"])
    assert plan["status"] == "draft"
    assert plan["mode"] == "creative"
    assert plan["dimensions"]["width"] == 3
    assert len(plan["palette"]) >= 3
    assert len(plan["phases"]) >= 3
    assert any(s.get("action") for s in plan["steps"])
    finish = [m for m in plan["materials"] if m["role"] == "finish"]
    assert finish, "expected finish material lines"
    assert all(m["required"] >= 0 for m in finish)
    assert plan["uncertainties"], "plan should state uncertainties"

    model = Plan.model_validate(plan)
    fp = model.approval_fingerprint()
    # Progress markers must not invalidate approval.
    model.steps[0].status = "completed"
    model.steps[0].completed_iterations = 1
    model.phases[0].status = "completed"
    assert model.approval_fingerprint() == fp
    # Design changes must invalidate approval.
    model.steps[0].title = "Changed title"
    assert model.approval_fingerprint() != fp


def test_approve_then_edit_resets_approval(paired):
    project = create_project(paired)
    pid = project["id"]
    plan = _generate(paired, pid)
    r = paired.post(f"/api/v1/projects/{pid}/plan/approve", json={"note": "looks good"})
    assert r.status_code == 200, r.text
    approved = r.json()["plan"]
    assert approved["status"] == "approved"
    assert approved["approved_at"]

    edited = paired.patch(f"/api/v1/projects/{pid}/plan", json={"title": "Renamed Hut"})
    assert edited.status_code == 200, edited.text
    new_plan = edited.json()["plan"]
    assert new_plan["status"] == "draft"
    assert new_plan["version"] == plan["version"] + 1
    assert new_plan["title"] == "Renamed Hut"
    assert new_plan["approved_at"] is None


def test_geometry_patch_rebuilds_steps_and_materials(paired):
    project = create_project(paired)
    pid = project["id"]
    plan = _generate(paired, pid)
    before_iterations = sum(s["repeat"] for s in plan["steps"] if s.get("action"))
    before_required = sum(m["required"] for m in plan["materials"] if m["role"] == "finish")
    r = paired.patch(f"/api/v1/projects/{pid}/plan", json={"footprint_w": 5, "height": 4})
    assert r.status_code == 200, r.text
    new_plan = r.json()["plan"]
    assert new_plan["dimensions"]["width"] == 5
    assert new_plan["dimensions"]["height"] == 4
    after_iterations = sum(s["repeat"] for s in new_plan["steps"] if s.get("action"))
    after_required = sum(m["required"] for m in new_plan["materials"] if m["role"] == "finish")
    assert after_iterations != before_iterations or after_required != before_required
    assert new_plan["status"] == "draft"
    assert new_plan["version"] == plan["version"] + 1


def test_revise_plan_creates_new_version(paired):
    project = create_project(paired)
    pid = project["id"]
    plan = _generate(paired, pid)
    r = paired.post(f"/api/v1/projects/{pid}/plan/revise", json={"instruction": "Make the roof taller and add more windows."})
    assert r.status_code == 200, r.text
    revised = r.json()["plan"]
    assert revised["version"] == plan["version"] + 1
    assert revised["status"] == "draft"
    assert revised["revisions"], "revision history should record the instruction"


def test_material_ledger_uses_confirmed_not_estimates(paired):
    project = create_project(paired)
    pid = project["id"]
    plan = _generate(paired, pid)
    finish = [m for m in plan["materials"] if m["role"] == "finish"]
    target = next((m for m in finish if m["required"] >= 3), finish[0])
    rid = target["id"]
    required = target["required"]

    # AI estimate must never reduce remaining.
    r = paired.patch(f"/api/v1/projects/{pid}/materials/{rid}", json={"estimated_quantity": 9999})
    assert r.status_code == 200, r.text
    m = next(x for x in r.json()["plan"]["materials"] if x["id"] == rid)
    assert m["remaining"] == required

    # User confirmation reduces remaining.
    r = paired.patch(f"/api/v1/projects/{pid}/materials/{rid}", json={"user_confirmed": 1})
    m = next(x for x in r.json()["plan"]["materials"] if x["id"] == rid)
    assert m["remaining"] == max(0, required - 1)

    # Visual confirmation is combined with max(), not added.
    r = paired.patch(f"/api/v1/projects/{pid}/materials/{rid}", json={"visually_confirmed": 2})
    m = next(x for x in r.json()["plan"]["materials"] if x["id"] == rid)
    assert m["remaining"] == max(0, required - 2)

    # Full confirmation marks the line Ready.
    r = paired.patch(f"/api/v1/projects/{pid}/materials/{rid}", json={"user_confirmed": required, "visually_confirmed": required})
    m = next(x for x in r.json()["plan"]["materials"] if x["id"] == rid)
    assert m["remaining"] == 0
    assert m["status"] == "Ready"


def test_material_substitute_resets_approval(paired):
    project = create_project(paired)
    pid = project["id"]
    plan = _generate(paired, pid)
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={}).status_code == 200
    finish = [m for m in plan["materials"] if m["role"] == "finish"]
    target = finish[0]
    r = paired.patch(
        f"/api/v1/projects/{pid}/materials/{target['id']}",
        json={"substitute_material_id": "minecraft:oak_planks", "substitute_name": "Oak Planks"},
    )
    assert r.status_code == 200, r.text
    new_plan = r.json()["plan"]
    assert new_plan["status"] == "draft"
    assert any(m["material_id"] == "minecraft:oak_planks" for m in new_plan["materials"])


def test_plan_requires_project_and_approval_requires_plan(paired):
    project = create_project(paired)
    pid = project["id"]
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={}).status_code == 409
    assert paired.post("/api/v1/projects/prj_missing/plan/generate").status_code == 404
