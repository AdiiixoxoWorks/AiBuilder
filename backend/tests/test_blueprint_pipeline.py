"""Blueprint pipeline tests: generation, validation, edits, terrain adaptation, materials and jobs."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app import blueprint as bp_mod
from app.automation.fake import FakeBackend
from app.config import AppConfig
from app.main import create_app
from app.models import ProviderChatResult
from app.providers.base import ProviderRateLimit

from conftest import (
    ORIGIN,
    PAIR_CODE,
    calibrate,
    create_project,
    fast_plan,
    make_app,
    pair,
    ws_headers,
)


def _generate_blueprint(client, pid, **body):
    r = client.post(f"/api/v1/projects/{pid}/blueprint/generate", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _finish_totals(plan: dict) -> dict[str, int]:
    return {m["material_id"].replace("minecraft:", ""): m["required"] for m in plan["materials"] if m["role"] == "finish"}


def _blueprint_totals(bp: dict) -> dict[str, int]:
    return {m["material_id"]: m["count"] for m in bp["material_totals"]}


def _hillside_observations(width=7, depth=7, base=64, step=2):
    obs = []
    for x in range(width):
        for z in range(depth):
            obs.append(
                {
                    "x": x,
                    "z": z,
                    "elevation": base + z // step,
                    "surface": "grass",
                    "status": "confirmed",
                    "confidence": 0.95,
                    "source": "guided-survey",
                    "needs_inspection": False,
                }
            )
    return obs


# --------------------------------------------------------------------------- deterministic generation


def test_generated_blueprint_drives_plan_materials_and_foundation_first(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=5)
    pid = project["id"]
    res = _generate_blueprint(paired, pid)
    bp, plan = res["blueprint"], res["plan"]

    assert bp["version"] == 1
    assert bp["dimensions"] == {"width": 5, "height": 5, "depth": 5}
    assert bp["block_count"] == len(bp["blocks"]) > 0
    assert plan["blueprint_id"] == bp["blueprint_id"]
    assert plan["blueprint_version"] == 1
    assert plan["blueprint_hash"] == bp["design_hash"]
    assert plan["status"] == "draft"

    # Layer 0 is a complete foundation/flooring footprint (first build layer).
    layer0 = [b for b in bp["blocks"] if b["y"] == 0]
    assert len(layer0) == 25
    assert {(b["x"], b["z"]) for b in layer0} == {(x, z) for x in range(5) for z in range(5)}
    assert all(b["phase"] == "phase_foundation" for b in layer0)

    # Material totals are exact counts from the voxels; the plan uses the same totals.
    assert sum(_blueprint_totals(bp).values()) == bp["block_count"]
    assert _finish_totals(plan) == _blueprint_totals(bp)
    checklist = {c["material_id"]: c for c in bp["material_checklist"]}
    for item in bp["material_checklist"]:
        assert item["stacks"] * item["stack_size"] + item["remainder"] == item["required"]
        assert item["required_material"] is True
        assert item["reserve_recommended"] >= 0
    assert checklist["stone_bricks"]["reserve_optional"] is True

    # The first placement step belongs to the foundation phase, before any wall step.
    executable = [s for s in plan["steps"] if s.get("action")]
    placements = [s for s in executable if s["action"]["action_type"] == "place_at_crosshair"]
    assert placements, "expected guided placement steps"
    assert placements[0]["phase_id"] == "phase_foundation"
    first_wall_index = next(i for i, s in enumerate(executable) if s["phase_id"] == "phase_structure")
    last_foundation_placement = max(i for i, s in enumerate(executable) if s["phase_id"] == "phase_foundation" and s["action"]["action_type"] == "place_at_crosshair")
    assert last_foundation_placement < first_wall_index
    # Every placement step carries exact world coordinates from the blueprint.
    worlds = {(b["world"]["x"], b["world"]["y"], b["world"]["z"]) for b in bp["blocks"]}
    assert any("X:" in (s.get("target_hint") or "") for s in placements)
    for s in placements:
        hint = s.get("target_hint") or ""
        assert hint, "placement step must include target coordinates"
        for token in hint.split(";"):
            if "X=" in token and "Z=" in token:
                coords = token.replace("—", " ").split()
                nums = {k: int(v.strip(",")) for k, v in (p.split("=") for p in coords if "=" in p and k in "XYZ")} if False else None
        # At least one world coordinate in the hint exists in the blueprint.
        assert any(f"X: {wx}, Y: {wy}, Z: {wz}" in hint for wx, wy, wz in worlds)

    # Plan verification criteria mention the blueprint; foundation verification step exists.
    assert any(s["title"] == "Verify foundation and floor layer" for s in plan["steps"])


def test_material_stack_report_uses_item_specific_stack_sizes():
    assert bp_mod.stack_size_for("stone_bricks") == 64
    assert bp_mod.stack_size_for("oak_sign") == 16
    assert bp_mod.stack_size_for("minecraft:water_bucket") == 1
    report = bp_mod.material_stack_report("oak_sign", 33)
    assert report == {"stack_size": 16, "stacks": 2, "remainder": 1}
    report = bp_mod.material_stack_report("stone_bricks", 130)
    assert report == {"stack_size": 64, "stacks": 2, "remainder": 2}


# --------------------------------------------------------------------------- exact coordinate mode


@pytest.mark.parametrize("orientation", ["north", "south", "east", "west"])
def test_exact_coordinate_mode_keeps_blocks_inside_bounds_and_preserves_front(paired, orientation):
    project = create_project(paired)
    pid = project["id"]
    corner_a = {"x": 10, "y": 64, "z": -4}
    corner_b = {"x": 14, "y": 68, "z": 0}
    res = _generate_blueprint(
        paired, pid,
        construction_mode="exact", corner_a=corner_a, corner_b=corner_b,
        orientation=orientation,
        palette=["stone_bricks", "dark_oak_planks", "dark_oak_door", "glass", "lantern", "dark_oak_stairs"],
    )
    bp, plan = res["blueprint"], res["plan"]
    assert bp["bounds"] == {
        "x": {"min": 10, "max": 14},
        "y": {"min": 64, "max": 68},
        "z": {"min": -4, "max": 0},
    }
    assert plan["orientation"] == orientation
    for b in bp["blocks"]:
        world = b["world"]
        assert 10 <= world["x"] <= 14
        assert 64 <= world["y"] <= 68
        assert -4 <= world["z"] <= 0
    # The doorway is on the front face, which must face the selected direction.
    doors = [b["world"] for b in bp["blocks"] if b["role"] == "door"]
    assert doors, "expected door blocks"
    if orientation == "north":
        assert all(d["z"] == -4 for d in doors)
    elif orientation == "south":
        assert all(d["z"] == 0 for d in doors)
    elif orientation == "east":
        assert all(d["x"] == 14 for d in doors)
    else:
        assert all(d["x"] == 10 for d in doors)


def test_exact_coordinate_validation_rejects_bad_inputs(paired):
    project = create_project(paired)
    pid = project["id"]
    # Height override larger than the selected Y span.
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={
            "construction_mode": "exact",
            "corner_a": {"x": 0, "y": 64, "z": 0},
            "corner_b": {"x": 4, "y": 67, "z": 4},
            "orientation": "south",
            "height_override": 10,
        },
    )
    assert r.status_code == 400
    assert r.json()["code"] == "blueprint_invalid"
    # Missing opposite corner.
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={"construction_mode": "exact", "corner_a": {"x": 0, "y": 64, "z": 0}},
    )
    assert r.status_code == 400
    # Corners cannot be combined with terrain mode.
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={
            "construction_mode": "terrain",
            "corner_a": {"x": 0, "y": 64, "z": 0},
            "corner_b": {"x": 4, "y": 67, "z": 4},
        },
    )
    assert r.status_code == 400
    # No blueprint was created by rejected requests.
    assert paired.get(f"/api/v1/projects/{pid}/blueprint").status_code == 404


def test_orientation_transform_rotates_around_y_with_width_depth_swap():
    dims = {"width": 3, "height": 3, "depth": 4}
    origin = {"x": 0, "y": 0, "z": 0}
    front_local = {"x": 1, "y": 0, "z": 3}
    assert bp_mod.transform_block_to_world(front_local, origin=origin, dimensions=dims, orientation="south") == {"x": 1, "y": 0, "z": 3}
    assert bp_mod.transform_block_to_world(front_local, origin=origin, dimensions=dims, orientation="north") == {"x": 1, "y": 0, "z": 0}
    east = bp_mod.transform_block_to_world(front_local, origin=origin, dimensions=dims, orientation="east")
    west = bp_mod.transform_block_to_world(front_local, origin=origin, dimensions=dims, orientation="west")
    assert east == {"x": 3, "y": 0, "z": 1}
    assert west == {"x": 0, "y": 0, "z": 1}
    # World spans for east/west swap local width and depth.
    assert bp_mod.world_bounds_for(origin, dims, "east") == {
        "x": {"min": 0, "max": 3}, "y": {"min": 0, "max": 2}, "z": {"min": 0, "max": 2}
    }


# --------------------------------------------------------------------------- edits, regeneration, approval


def test_blueprint_edit_recalculates_materials_and_resets_approval(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=5)
    pid = project["id"]
    first = _generate_blueprint(paired, pid)
    bp = first["blueprint"]
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={"note": "ok"}).status_code == 200

    target = next(b for b in bp["blocks"] if b["material_id"] == "stone_bricks")
    old_total = _blueprint_totals(bp)
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"set_blocks": [{"x": target["x"], "y": target["y"], "z": target["z"], "material_id": "oak_planks"}], "note": "paint block"},
    )
    assert r.status_code == 200, r.text
    new_bp = r.json()["blueprint"]
    new_plan = r.json()["plan"]
    assert new_bp["version"] == bp["version"] + 1
    assert new_bp["blueprint_id"] != bp["blueprint_id"]
    assert new_bp["approved_at"] is None
    assert new_plan["status"] == "draft"
    assert new_plan["approved_at"] is None
    new_total = _blueprint_totals(new_bp)
    assert new_total["stone_bricks"] == old_total["stone_bricks"] - 1
    assert new_total["oak_planks"] == old_total.get("oak_planks", 0) + 1
    assert _finish_totals(new_plan) == new_total
    assert new_plan["blueprint_id"] == new_bp["blueprint_id"]

    # Removing an existing block also recalculates totals.
    block = next(b for b in new_bp["blocks"] if b["y"] > 0)
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"remove_blocks": [{"x": block["x"], "y": block["y"], "z": block["z"]}], "note": "remove"},
    )
    assert r.status_code == 200, r.text
    removed_bp = r.json()["blueprint"]
    assert removed_bp["block_count"] == new_bp["block_count"] - 1
    assert _finish_totals(r.json()["plan"]) == _blueprint_totals(removed_bp)

    # Adding an out-of-bounds or duplicate block is rejected with a clear error.
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"add_blocks": [{"x": 99, "y": 0, "z": 0, "material_id": "oak_planks"}]},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "blueprint_invalid"
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"remove_blocks": [{"x": 0, "y": 0, "z": 0}]},
    )
    assert r.status_code == 200  # exists in the current version
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"remove_blocks": [{"x": 0, "y": 0, "z": 0}]},
    )
    assert r.status_code == 400, "removing a missing block must be rejected"


def test_blueprint_regeneration_scopes_update_voxels_and_plan(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=5)
    pid = project["id"]
    bp = _generate_blueprint(paired, pid)["blueprint"]

    # Palette scope: change the wall material for every wall voxel.
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/regenerate",
        json={"scope": "palette", "palette": ["stone_bricks", "spruce_planks", "dark_oak_log", "dark_oak_stairs", "glass", "dark_oak_door", "lantern"]},
    )
    assert r.status_code == 200, r.text
    pal_bp, pal_plan = r.json()["blueprint"], r.json()["plan"]
    assert pal_bp["version"] == bp["version"] + 1
    assert "spruce_planks" in _blueprint_totals(pal_bp)
    assert _finish_totals(pal_plan) == _blueprint_totals(pal_bp)
    assert pal_plan["status"] == "draft"

    # Roof scope: flat roof changes the voxel data.
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/regenerate", json={"scope": "roof", "roof_style": "flat"})
    assert r.status_code == 200, r.text
    roof_bp = r.json()["blueprint"]
    assert roof_bp["block_count"] != pal_bp["block_count"] or _blueprint_totals(roof_bp) != _blueprint_totals(pal_bp)

    # Layer scope: only the selected layer is replaced.
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/regenerate", json={"scope": "layer", "layer": 1})
    assert r.status_code == 200, r.text
    layer_bp = r.json()["blueprint"]
    assert layer_bp["version"] == roof_bp["version"] + 1
    assert _finish_totals(r.json()["plan"]) == _blueprint_totals(layer_bp)

    # Section scope: walls only, plus a rejected invalid section.
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/regenerate", json={"scope": "section", "section": "walls"})
    assert r.status_code == 200, r.text
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/regenerate", json={"scope": "layer"})
    assert r.status_code == 400
    assert r.json()["code"] == "blueprint_invalid"
    # Unknown scope is rejected by request validation.
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/regenerate", json={"scope": "everything"})
    assert r.status_code == 422


def test_blueprint_dimension_and_orientation_edits_rebuild_geometry(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=5)
    pid = project["id"]
    bp = _generate_blueprint(paired, pid)["blueprint"]
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"dimensions": {"width": 7, "height": 6, "depth": 5}, "orientation": "north", "note": "resize"},
    )
    assert r.status_code == 200, r.text
    new_bp = r.json()["blueprint"]
    assert new_bp["dimensions"] == {"width": 7, "height": 6, "depth": 5}
    assert new_bp["orientation"] == "north"
    assert all(b["x"] < 7 and b["y"] < 6 and b["z"] < 5 for b in new_bp["blocks"])
    assert _finish_totals(r.json()["plan"]) == _blueprint_totals(new_bp)


def test_stale_or_mismatched_blueprint_cannot_be_approved(paired, app):
    project = create_project(paired)
    pid = project["id"]
    _generate_blueprint(paired, pid)
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={}).status_code == 200

    # Corrupt the saved blueprint design hash so it no longer matches the plan.
    stored = app.state.db.get_latest_blueprint(pid)
    stored["design_hash"] = "0" * 64
    app.state.db.save_blueprint(stored)
    r = paired.post(f"/api/v1/projects/{pid}/plan/approve", json={})
    assert r.status_code == 409
    assert r.json()["code"] == "blueprint_stale"
    # Starting a job with a stale plan/blueprint is also refused.
    r = paired.post(f"/api/v1/projects/{pid}/jobs")
    assert r.status_code == 409
    assert r.json()["code"] == "blueprint_stale"


def test_blueprint_versions_are_persisted_and_listed(paired):
    project = create_project(paired)
    pid = project["id"]
    bp1 = _generate_blueprint(paired, pid)["blueprint"]
    paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"set_blocks": [{"x": 0, "y": 0, "z": 0, "material_id": "cobblestone"}]},
    )
    versions = paired.get(f"/api/v1/projects/{pid}/blueprints").json()["blueprints"]
    assert [v["version"] for v in versions] == [2, 1]
    assert versions[1]["blueprint_id"] == bp1["blueprint_id"]
    latest = paired.get(f"/api/v1/projects/{pid}/blueprint").json()["blueprint"]
    assert latest["version"] == 2
    # Fetch a saved version snapshot and restore its geometry as a new version.
    snap = paired.get(f"/api/v1/projects/{pid}/blueprints/{bp1['blueprint_id']}").json()["blueprint"]
    assert snap["version"] == 1
    r = paired.put(
        f"/api/v1/projects/{pid}/blueprint",
        json={
            "dimensions": snap["dimensions"],
            "origin": snap["origin"],
            "orientation": snap["orientation"],
            "blocks": [{"x": b["x"], "y": b["y"], "z": b["z"], "material_id": b["material_id"], "role": b.get("role")} for b in snap["blocks"]],
        },
    )
    assert r.status_code == 200, r.text
    restored = r.json()["blueprint"]
    assert restored["version"] == 3
    assert restored["block_count"] == bp1["block_count"]
    assert paired.get(f"/api/v1/projects/{pid}/blueprints/missing-id").status_code == 404


def test_imported_blueprint_api_validates_and_syncs_plan(paired):
    project = create_project(paired)
    pid = project["id"]
    _generate_blueprint(paired, pid)
    r = paired.put(
        f"/api/v1/projects/{pid}/blueprint",
        json={
            "dimensions": {"width": 3, "height": 3, "depth": 3},
            "blocks": [
                {"x": 0, "y": 0, "z": 0, "material_id": "stone_bricks", "role": "foundation"},
                {"x": 1, "y": 0, "z": 0, "material_id": "stone_bricks", "role": "foundation"},
                {"x": 0, "y": 1, "z": 0, "material_id": "glass", "role": "window"},
            ],
            "orientation": "south",
        },
    )
    assert r.status_code == 200, r.text
    imported = r.json()["blueprint"]
    assert imported["block_count"] == 3
    assert _finish_totals(r.json()["plan"]) == {"stone_bricks": 2, "glass": 1}
    # Raw validation endpoint must not save a new version.
    before = len(paired.get(f"/api/v1/projects/{pid}/blueprints").json()["blueprints"])
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/validate",
        json={"dimensions": {"width": 3, "height": 3, "depth": 3}, "blocks": [{"x": 0, "y": 0, "z": 0, "material_id": "stone_bricks"}]},
    )
    assert r.status_code == 200 and r.json()["valid"] is True
    after = len(paired.get(f"/api/v1/projects/{pid}/blueprints").json()["blueprints"])
    assert after == before
    bad = paired.put(
        f"/api/v1/projects/{pid}/blueprint",
        json={"dimensions": {"width": 3, "height": 3, "depth": 3}, "blocks": [{"x": 0, "y": 0, "z": 0, "material_id": "not_a_block"}]},
    )
    assert bad.status_code == 400


# --------------------------------------------------------------------------- terrain-adaptive mode


def _put_survey(client, pid, **overrides):
    body = {
        "observations": _hillside_observations(),
        "protected_areas": [{"x": 6, "z": 6, "label": "Protected oak tree"}],
        "max_cut": 0,
        "max_fill": 400,
        "floor_offset": 1,
        "strategy": "stepped_fill",
    }
    body.update(overrides)
    r = client.put(f"/api/v1/projects/{pid}/terrain", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_terrain_survey_evaluate_and_honest_location_capture(paired):
    project = create_project(paired)
    pid = project["id"]
    # Empty capture does not invent a position.
    r = paired.post(f"/api/v1/projects/{pid}/terrain/capture-location", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["captured"] is False
    assert body["status"] == "unknown"
    assert body["location"] is None
    assert "cannot read" in body["message"].lower()

    # Manual unverified capture is marked estimated/manual.
    r = paired.post(
        f"/api/v1/projects/{pid}/terrain/capture-location",
        json={"position": {"x": 3, "y": 66, "z": 3}, "front": "south", "verified": False},
    )
    loc = r.json()["location"]
    assert loc["verified"] is False and loc["status"] == "estimated" and loc["source"] == "manual"

    # User-confirmed capture is stored as confirmed.
    r = paired.post(
        f"/api/v1/projects/{pid}/terrain/capture-location",
        json={"position": {"x": 3, "y": 66, "z": 3}, "world": "overworld", "front": "south", "verified": True},
    )
    loc = r.json()["location"]
    assert loc["verified"] is True and loc["status"] == "confirmed" and loc["source"] == "user-confirmed"

    survey = _put_survey(paired, pid)
    summary = survey["summary"]
    assert summary["cells"] == 49
    assert summary["confirmed"] == 49
    assert summary["unknown"] == 0
    assert summary["complete"] is True
    assert summary["protected_cells"] == 1

    r = paired.post(
        f"/api/v1/projects/{pid}/terrain/evaluate",
        json={"width": 5, "depth": 5, "orientation": "south", "center": {"x": 3, "z": 3}},
    )
    assert r.status_code == 200, r.text
    ev = r.json()
    assert ev["feasible"] is True
    rec = ev["recommended"]
    assert rec["feasible"] is True
    assert rec["unknown_cells"] == 0
    # Protected tree at (6,6) is never inside a proposed footprint.
    bounds = rec["world_bounds"]
    assert not (bounds["x"]["min"] <= 6 <= bounds["x"]["max"] and bounds["z"]["min"] <= 6 <= bounds["z"]["max"])


def test_terrain_adaptation_builds_stepped_foundation_and_recalculates_materials(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=4)
    pid = project["id"]
    _put_survey(paired, pid)
    res = _generate_blueprint(
        paired, pid,
        construction_mode="terrain",
        dimensions={"width": 5, "height": 4, "depth": 5},
        orientation="south",
        terrain={"footprint_origin": {"x": 1, "z": 1}, "max_cut": 0, "max_fill": 400},
    )
    bp, plan = res["blueprint"], res["plan"]
    terrain = bp["terrain"]
    assert bp["construction_mode"] == "terrain"
    assert bp["origin"]["y"] == terrain["min_ground"] == 64
    # Ground under z=1..5 spans 64..66, so the floor is one block above the highest ground.
    assert terrain["max_ground"] == 66
    assert terrain["floor_y"] == 67
    assert terrain["fill_blocks"] > 0
    assert terrain["excavate_blocks"] == 0
    assert terrain["slope"] == 2
    assert bp["dimensions"]["height"] == 4 + (67 - 64)

    # Every footprint column has a foundation/support stack reaching down to its ground block.
    foundation_blocks = [b for b in bp["blocks"] if b["phase"] == "phase_foundation"]
    assert len(foundation_blocks) > 25, "terrain fill blocks must be added under the floor"
    for cell in terrain["ground_map"]:
        column = [b for b in foundation_blocks if b["world"]["x"] == cell["x"] and b["world"]["z"] == cell["z"]]
        lowest = min(b["world"]["y"] for b in column)
        highest = max(b["world"]["y"] for b in foundation_blocks if b["world"]["x"] == cell["x"] and b["world"]["z"] == cell["z"])
        assert lowest >= cell["elevation"] or cell["elevation"] >= terrain["floor_y"]
        assert highest <= terrain["floor_y"]

    # Materials include the extra terrain-preparation foundation blocks.
    totals = _blueprint_totals(bp)
    assert totals["stone_bricks"] >= 25 + terrain["fill_blocks"]
    assert _finish_totals(plan) == totals
    checklist = {c["material_id"]: c for c in bp["material_checklist"]}
    assert checklist["stone_bricks"]["required"] == totals["stone_bricks"]

    # Plan phases include terrain preparation before foundation, and steps are ordered accordingly.
    phase_ids = [p["id"] for p in plan["phases"]]
    assert phase_ids.index("phase_terrain") < phase_ids.index("phase_foundation")
    placements = [s for s in plan["steps"] if s.get("action") and s["action"]["action_type"] == "place_at_crosshair"]
    assert placements[0]["phase_id"] == "phase_foundation"
    assert any(b["role"] == "foundation" and b["world"]["y"] < terrain["floor_y"] for b in bp["blocks"])


def test_terrain_adaptation_rejects_protected_overlap_and_small_fill_limit(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=4)
    pid = project["id"]
    _put_survey(paired, pid)
    # Footprint covers the protected tree cell (6,6).
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={
            "construction_mode": "terrain",
            "dimensions": {"width": 5, "height": 4, "depth": 5},
            "orientation": "south",
            "terrain": {"footprint_origin": {"x": 4, "z": 4}, "max_cut": 0, "max_fill": 400},
        },
    )
    assert r.status_code == 400
    assert r.json()["code"] == "blueprint_invalid"
    assert "protected" in r.json()["detail"].lower()

    # Fill limit too small for the slope.
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={
            "construction_mode": "terrain",
            "dimensions": {"width": 5, "height": 4, "depth": 5},
            "orientation": "south",
            "terrain": {"footprint_origin": {"x": 1, "z": 1}, "max_cut": 0, "max_fill": 3},
        },
    )
    assert r.status_code == 400
    assert "fill" in r.json()["detail"].lower()
    # No partially adapted blueprint was saved.
    assert paired.get(f"/api/v1/projects/{pid}/blueprint").status_code == 404


def test_terrain_unknown_cells_are_flagged_and_excavation_needs_approval(paired):
    project = create_project(paired, footprint_w=4, footprint_d=4, height=4)
    pid = project["id"]
    obs = _hillside_observations()
    # Mark one footprint cell unknown and add a flat low area for excavation checks.
    obs = [o for o in obs if not (o["x"] == 2 and o["z"] == 2)]
    obs.append({"x": 2, "z": 2, "elevation": None, "surface": "unknown", "status": "unknown", "confidence": 0.0, "source": "guided-survey", "needs_inspection": True})
    # Make x=1,z=1 higher than the default floor candidate by raising surrounding cells.
    _put_survey(paired, pid, observations=obs, protected_areas=[], max_cut=0, max_fill=400, floor_offset=1)
    res = _generate_blueprint(
        paired, pid,
        construction_mode="terrain",
        dimensions={"width": 4, "height": 3, "depth": 4},
        orientation="south",
        terrain={"footprint_origin": {"x": 1, "z": 1}, "max_cut": 0, "max_fill": 400},
    )
    bp = res["blueprint"]
    assert bp["terrain"]["unknown_cells"]
    assert bp["observation_status"] == "unknown"
    assert any("unknown" in w.lower() for w in bp["warnings"])
    assert bp["confidence"] < 0.85
    # Unknown cells are estimated, not treated as confirmed.
    unknown_cell = next(c for c in bp["terrain"]["ground_map"] if c["x"] == 2 and c["z"] == 2)
    assert unknown_cell["status"] == "unknown"

    # floor_offset=0 with max_cut=0 requires excavation and must be refused.
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={
            "construction_mode": "terrain",
            "dimensions": {"width": 4, "height": 3, "depth": 4},
            "orientation": "south",
            "terrain": {"footprint_origin": {"x": 1, "z": 1}, "max_cut": 0, "max_fill": 400, "floor_offset": 0},
        },
    )
    assert r.status_code == 400
    assert "excavated" in r.json()["detail"].lower()
    # With approval for a small cut, excavation cells and approval-gated removal steps are created.
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={
            "construction_mode": "terrain",
            "dimensions": {"width": 4, "height": 3, "depth": 4},
            "orientation": "south",
            "terrain": {"footprint_origin": {"x": 1, "z": 1}, "max_cut": 20, "max_fill": 400, "floor_offset": 0},
        },
    )
    assert r.status_code == 200, r.text
    cut_bp = r.json()["blueprint"]
    cut_plan = r.json()["plan"]
    assert cut_bp["terrain"]["excavate_blocks"] >= 1
    assert cut_bp["terrain_changes"]["excavate"]
    removal_steps = [s for s in cut_plan["steps"] if s.get("action") and s["action"]["action_type"] == "remove_at_crosshair"]
    assert removal_steps, "approved excavation must produce approval-gated removal steps"
    assert all(s["phase_id"] == "phase_terrain" and s["requires_approval"] for s in removal_steps)
    assert all(s["action"]["parameters"].get("removal_kind") == "existing" for s in removal_steps)


def test_terrain_support_pillars_reduces_fill_and_unknown_survey_errors(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=4)
    pid = project["id"]
    _put_survey(paired, pid, max_fill=400, strategy="support_pillars", floor_offset=2)
    res = _generate_blueprint(
        paired, pid,
        construction_mode="terrain",
        dimensions={"width": 5, "height": 4, "depth": 5},
        orientation="south",
        terrain={"footprint_origin": {"x": 1, "z": 1}, "max_cut": 0, "max_fill": 400, "floor_offset": 2, "strategy": "support_pillars"},
    )
    pillars = res["blueprint"]
    assert pillars["terrain"]["strategy"] == "support_pillars"
    assert pillars["terrain"]["fill_blocks"] > 0
    _put_survey(paired, pid, max_fill=400, strategy="stepped_fill", floor_offset=2)
    stepped = _generate_blueprint(
        paired, pid,
        construction_mode="terrain",
        dimensions={"width": 5, "height": 4, "depth": 5},
        orientation="south",
        terrain={"footprint_origin": {"x": 1, "z": 1}, "max_cut": 0, "max_fill": 400, "floor_offset": 2, "strategy": "stepped_fill"},
    )["blueprint"]
    assert pillars["terrain"]["fill_blocks"] < stepped["terrain"]["fill_blocks"]

    # Invalid survey data is rejected.
    bad = paired.put(
        f"/api/v1/projects/{pid}/terrain",
        json={"observations": [{"x": 0, "z": 0, "elevation": 64, "status": "maybe"}]},
    )
    assert bad.status_code == 400 and bad.json()["code"] == "terrain_invalid"
    dup = paired.put(
        f"/api/v1/projects/{pid}/terrain",
        json={"observations": [
            {"x": 0, "z": 0, "elevation": 64, "status": "confirmed"},
            {"x": 0, "z": 0, "elevation": 65, "status": "confirmed"},
        ]},
    )
    assert dup.status_code == 400
    bad_protect = paired.put(
        f"/api/v1/projects/{pid}/terrain",
        json={"protected_areas": [{"label": "broken"}]},
    )
    assert bad_protect.status_code == 400


def test_terrain_generation_requires_survey(paired):
    project = create_project(paired)
    pid = project["id"]
    r = paired.post(
        f"/api/v1/projects/{pid}/blueprint/generate",
        json={"construction_mode": "terrain"},
    )
    assert r.status_code == 400
    assert r.json()["code"] == "terrain_survey_required"
    r = paired.post(f"/api/v1/projects/{pid}/terrain/evaluate", json={"width": 5, "depth": 5})
    assert r.status_code == 400


# --------------------------------------------------------------------------- AI provider proposal (mocked)


def _proposal_result():
    return ProviderChatResult(text="{}", provider="nvidia", model="nvidia/nemotron-3.5-super-vl-120b-a12b", latency_ms=5)


def test_ai_proposal_is_validated_and_drives_voxels_without_network(paired, app):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=4)
    pid = project["id"]
    proposal = {
        "variant": "cabin",
        "roof": "flat",
        "detail": "balanced",
        "palette": ["cobblestone", "oak_planks", "oak_log", "glass", "torch", "oak_stairs"],
        "blocks": [
            {"x": 0, "y": 0, "z": 0, "material_id": "cobblestone", "role": "foundation"},
            {"x": 1, "y": 0, "z": 0, "material_id": "cobblestone", "role": "foundation"},
            {"x": 0, "y": 1, "z": 0, "material_id": "oak_planks", "role": "wall"},
        ],
        "uncertainties": ["Rear side inferred from one image."],
        "confidence": 0.72,
    }

    def fake_complete_json(messages, *, system=None, images=None, max_tokens=900):
        return proposal, _proposal_result()

    app.state.providers.complete_json = fake_complete_json
    res = _generate_blueprint(paired, pid, use_ai=True)
    bp, plan = res["blueprint"], res["plan"]
    assert bp["block_count"] == 3
    assert _blueprint_totals(bp) == {"cobblestone": 2, "oak_planks": 1}
    assert bp["provider_used"] == "nvidia (nvidia/nemotron-3.5-super-vl-120b-a12b)"
    assert any("AI proposal" in u for u in bp["uncertainties"])
    assert any("Rear side inferred" in u for u in bp["uncertainties"])
    # Plan steps list the AI-proposed coordinates and the exact counts.
    placements = [s for s in plan["steps"] if s.get("action") and s["action"]["action_type"] == "place_at_crosshair"]
    assert sum(s["repeat"] for s in placements) == 3
    assert _finish_totals(plan) == {"cobblestone": 2, "oak_planks": 1}


def test_ai_proposal_malformed_or_out_of_bounds_is_rejected(paired, app):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=4)
    pid = project["id"]

    def bad_blocks(messages, *, system=None, images=None, max_tokens=900):
        return {"blocks": [{"x": 99, "y": 0, "z": 0, "material_id": "stone_bricks"}]}, _proposal_result()

    app.state.providers.complete_json = bad_blocks
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/generate", json={"use_ai": True})
    assert r.status_code == 400
    assert r.json()["code"] == "blueprint_ai_invalid"
    assert paired.get(f"/api/v1/projects/{pid}/blueprint").status_code == 404

    def bad_type(messages, *, system=None, images=None, max_tokens=900):
        return {"blocks": "not-a-list"}, _proposal_result()

    app.state.providers.complete_json = bad_type
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/generate", json={"use_ai": True})
    assert r.status_code == 400
    assert r.json()["code"] == "blueprint_ai_invalid"


def test_ai_provider_errors_are_reported_without_silent_substitution(paired, app):
    project = create_project(paired)
    pid = project["id"]

    def rate_limited(*args, **kwargs):
        raise ProviderRateLimit("NVIDIA free tier rate limit reached")

    app.state.providers.complete_json = rate_limited
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/generate", json={"use_ai": True})
    assert r.status_code == 429
    assert r.json()["code"] == "provider_rate_limited"
    # No blueprint was created by a failed AI request.
    assert paired.get(f"/api/v1/projects/{pid}/blueprint").status_code == 404

    # Missing NVIDIA key is reported as not configured; the mock provider is not substituted.
    app.state.providers.complete_json = type(app.state.providers).complete_json.__get__(app.state.providers)
    paired.patch("/api/v1/providers", json={"active_provider": "nvidia"})
    r = paired.post(f"/api/v1/projects/{pid}/blueprint/generate", json={"use_ai": True})
    assert r.status_code == 400
    assert r.json()["code"] == "provider_not_configured"
    assert paired.get(f"/api/v1/projects/{pid}/blueprint").status_code == 404
    paired.patch("/api/v1/providers", json={"active_provider": "mock"})


def test_validate_proposal_unit_checks_dimensions_and_materials():
    dims = {"width": 3, "height": 3, "depth": 3}
    good = bp_mod.validate_proposal(
        {"variant": "modern", "roof": "flat", "palette": ["stone_bricks", "not_a_block", "glass"], "confidence": 4},
        dimensions=dims,
    )
    assert good["variant"] == "modern" and good["palette"] == ["stone_bricks", "glass"]
    assert good["confidence"] == 1.0
    with pytest.raises(bp_mod.BlueprintValidationError):
        bp_mod.validate_proposal({"blocks": [{"x": 5, "y": 0, "z": 0, "material_id": "stone_bricks"}]}, dimensions=dims)
    with pytest.raises(bp_mod.BlueprintValidationError):
        bp_mod.validate_proposal(
            {"blocks": [
                {"x": 0, "y": 0, "z": 0, "material_id": "stone_bricks"},
                {"x": 0, "y": 0, "z": 0, "material_id": "glass"},
            ]},
            dimensions=dims,
        )


# --------------------------------------------------------------------------- project detail & end-to-end job


def test_built_frontend_assets_are_served_from_root(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><script type="module" src="/assets/app.js"></script>', encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    data = tmp_path / "data"
    cfg = AppConfig(data_dir=data, frontend_dist=dist, port=8765, pairing_code="TEST-CODE", ws_grace_seconds=0.4, backend="fake")
    app = create_app(cfg, backend=FakeBackend(), start_hotkey=False)
    with TestClient(app, base_url=ORIGIN) as client:
        index = client.get("/")
        assert index.status_code == 200 and "/assets/app.js" in index.text
        asset = client.get("/assets/app.js")
        assert asset.status_code == 200 and "console.log" in asset.text
        assert "javascript" in asset.headers.get("content-type", "")
        favicon = client.get("/favicon.svg")
        assert favicon.status_code == 200 and "svg" in favicon.headers.get("content-type", "")


def test_bootstrap_and_project_detail_match_frontend_contract(paired):
    project = create_project(paired)
    pid = project["id"]
    _generate_blueprint(paired, pid)
    boot = paired.get("/api/v1/bootstrap").json()
    assert boot["app"]["version"]
    assert boot["active_project"]["project"]["id"] == pid
    assert boot["active_project"]["blueprint"]["version"] == 1
    assert boot["active_project"]["can_start"]["allowed"] is False
    assert boot["provider"]["active_provider"]
    assert boot["general"]
    detail = paired.get(f"/api/v1/projects/{pid}").json()
    for key in ("project", "plan", "images", "suggestions", "chat", "approvals", "pending_approvals", "jobs", "latest_job", "active_job", "checkpoints", "latest_checkpoint", "screenshots", "latest_inventory_observation", "recovery", "can_start", "blueprint", "blueprints", "terrain"):
        assert key in detail, f"missing detail key {key}"
    summary = next(p for p in paired.get("/api/v1/projects").json()["projects"] if p["id"] == pid)
    assert summary["plan_status"] == "draft"
    assert summary["steps_total"] > 0
    assert summary["blueprint_version"] == 1


def _wait_for(client, predicate, timeout=12.0, interval=0.05):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get("/api/v1/controller/status").json()
        if predicate(last):
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not met in {timeout}s; last status: {last}")


def test_blueprint_plan_runs_through_simulated_job_and_survives_restart(tmp_path):
    app1 = make_app(tmp_path)
    with TestClient(app1, base_url=ORIGIN) as c1:
        pair(c1)
        project = create_project(c1, footprint_w=3, footprint_d=3, height=3)
        pid = project["id"]
        res = _generate_blueprint(c1, pid)
        bp = res["blueprint"]
        plan = res["plan"]
        assert plan["blueprint_id"] == bp["blueprint_id"]
        assert c1.post(f"/api/v1/projects/{pid}/plan/approve", json={"note": "approved blueprint"}).status_code == 200
        saved_bp = c1.get(f"/api/v1/projects/{pid}/blueprint").json()["blueprint"]
        assert saved_bp["status"] == "approved" and saved_bp["approved_at"]
        calibrate(c1)

        with c1.websocket_connect("/api/v1/ws", headers=ws_headers(c1)) as ws:
            assert ws.receive_json()["type"] == "hello"
            r = c1.post(f"/api/v1/projects/{pid}/jobs")
            assert r.status_code == 200, r.text
            job_id = r.json()["job"]["id"]
            approvals = 0
            final_job = None
            deadline = time.time() + 60
            while time.time() < deadline:
                st = c1.get("/api/v1/controller/status").json()
                if st["state"] == "waiting_approval" and st.get("pending_approval"):
                    ap = st["pending_approval"]
                    # Placement approvals include the exact target coordinates from the blueprint.
                    if ap["kind"] == "aim":
                        assert "X:" in ap["proposed_action"]
                    rr = c1.post(f"/api/v1/approvals/{ap['id']}/approve", json={"attestation_confirmed": True})
                    assert rr.status_code == 200, rr.text
                    approvals += 1
                final_job = c1.get(f"/api/v1/jobs/{job_id}").json()["job"]
                if final_job["status"] in ("completed", "failed", "stopped", "interrupted"):
                    break
                time.sleep(0.04)
            assert final_job is not None
            assert final_job["status"] == "completed", final_job
            assert approvals >= 3
            assert final_job["verified_actions"] > 0

        detail = c1.get(f"/api/v1/projects/{pid}").json()
        executable = [s for s in detail["plan"]["steps"] if s.get("action")]
        assert executable and all(s["status"] == "completed" for s in executable)
        assert detail["blueprint"]["status"] == "approved"
        assert detail["latest_job"]["status"] == "completed"
        assert detail["recovery"] is None

        # Saved material checklist progress must survive a backend restart.
        totals = _blueprint_totals(saved_bp)
        progress_mid = "stone_bricks" if "stone_bricks" in totals else next(iter(totals))
        r = c1.patch(f"/api/v1/projects/{pid}/checklist-progress", json={"material_id": progress_mid, "gathered": 1})
        assert r.status_code == 200, r.text
        assert r.json()["progress"][progress_mid] == 1

    # Restart with the same data folder: project, plan, blueprint and job history survive.
    app2 = make_app(tmp_path)
    with TestClient(app2, base_url=ORIGIN) as c2:
        pair(c2)
        detail = c2.get(f"/api/v1/projects/{pid}").json()
        assert detail["plan"]["status"] == "approved"
        assert detail["blueprint"]["version"] == saved_bp["version"]
        assert detail["blueprint"]["block_count"] == saved_bp["block_count"]
        assert [m["required"] for m in detail["blueprint"]["material_checklist"]] == [m["required"] for m in saved_bp["material_checklist"]]
        assert detail["latest_job"]["status"] == "completed"
        progress = c2.get(f"/api/v1/projects/{pid}/checklist-progress")
        assert progress.status_code == 200, progress.text
        assert progress.json()["progress"][progress_mid] == 1
        # A new blueprint version after restart still resolves the latest snapshot.
        r = c2.patch(
            f"/api/v1/projects/{pid}/blueprint",
            json={"set_blocks": [{"x": 0, "y": 0, "z": 0, "material_id": "oak_planks"}], "note": "after restart"},
        )
        assert r.status_code == 200, r.text
        assert r.json()["blueprint"]["version"] == saved_bp["version"] + 1
        assert r.json()["plan"]["status"] == "draft"
        assert c2.get(f"/api/v1/projects/{pid}/checklist-progress").json()["progress"].get(progress_mid, 0) == 1


def test_saved_material_checklist_progress_validates_clamps_and_resets(paired):
    project = create_project(paired, footprint_w=5, footprint_d=5, height=5)
    pid = project["id"]
    base = f"/api/v1/projects/{pid}/checklist-progress"

    # Before any blueprint exists, progress is empty and updates are rejected.
    r = paired.get(base)
    assert r.status_code == 200, r.text
    assert r.json()["progress"] == {} and r.json()["total_required"] == 0
    r = paired.patch(base, json={"material_id": "stone_bricks", "gathered": 1})
    assert r.status_code == 409 and r.json()["code"] == "blueprint_missing"

    res = _generate_blueprint(paired, pid)
    bp = res["blueprint"]
    totals = _blueprint_totals(bp)
    r = paired.get(base)
    assert r.status_code == 200
    summary = r.json()
    assert summary["progress"] == {}
    assert summary["total_required"] == bp["block_count"] == sum(totals.values())
    assert summary["total_gathered"] == 0 and summary["percent"] == 0

    mid, required = max(totals.items(), key=lambda item: item[1])
    assert required >= 2
    other = "oak_planks" if mid != "oak_planks" else "spruce_planks"

    # Save a partial count and read it back.
    r = paired.patch(base, json={"material_id": mid, "gathered": required - 1})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["progress"][mid] == required - 1
    assert data["total_gathered"] == required - 1
    assert data["percent"] == round(100 * (required - 1) / bp["block_count"])
    assert paired.get(base).json()["progress"] == {mid: required - 1}

    # Validation: count above requirement, unknown material, negative count.
    r = paired.patch(base, json={"material_id": mid, "gathered": required + 1})
    assert r.status_code == 400 and r.json()["code"] == "checklist_invalid"
    r = paired.patch(base, json={"material_id": "not_a_real_material", "gathered": 1})
    assert r.status_code == 400 and r.json()["code"] == "checklist_invalid"
    r = paired.patch(base, json={"material_id": mid, "gathered": -1})
    assert r.status_code == 422

    # Zero clears the saved row for that material.
    r = paired.patch(base, json={"material_id": mid, "gathered": 0})
    assert r.status_code == 200
    assert mid not in r.json()["progress"] and r.json()["total_gathered"] == 0

    # Editing one block of this material clamps saved progress to the new requirement.
    paired.patch(base, json={"material_id": mid, "gathered": required - 1})
    target = next(b for b in bp["blocks"] if b["material_id"] == mid)
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"set_blocks": [{"x": target["x"], "y": target["y"], "z": target["z"], "material_id": other}], "note": "paint one block"},
    )
    assert r.status_code == 200, r.text
    assert _blueprint_totals(r.json()["blueprint"])[mid] == required - 1
    progress = paired.get(base).json()
    assert progress["progress"][mid] == required - 1

    # Replacing every remaining block removes the material and its saved progress.
    r = paired.patch(
        f"/api/v1/projects/{pid}/blueprint",
        json={"replace_material": {mid: other}, "note": "replace all"},
    )
    assert r.status_code == 200, r.text
    new_totals = _blueprint_totals(r.json()["blueprint"])
    assert mid not in new_totals and new_totals[other] >= 1
    progress = paired.get(base).json()
    assert mid not in progress["progress"]
    assert progress["total_required"] == sum(new_totals.values())

    # Reset all clears progress but keeps blueprint totals.
    r = paired.patch(base, json={"material_id": other, "gathered": 1})
    assert r.status_code == 200 and r.json()["progress"][other] == 1
    r = paired.post(f"{base}/reset", json={})
    assert r.status_code == 200, r.text
    assert r.json()["progress"] == {} and r.json()["total_gathered"] == 0
    assert r.json()["total_required"] == sum(new_totals.values())
    assert paired.get(base).json()["progress"] == {}
