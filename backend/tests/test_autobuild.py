"""Tests for the experimental GUI auto-build planner and job mode."""
from __future__ import annotations

import math
import time

from conftest import ORIGIN, calibrate, create_project, pair, ws_headers


def test_parse_target_coords_reads_new_and_legacy_hints():
    from app import autobuild

    new = "Place 2 × Stone Bricks at:\nX: 1, Y: 2, Z: 3\nX: 4, Y: 5, Z: 6"
    assert autobuild.parse_target_coords(new) == [(1, 2, 3), (4, 5, 6)]
    legacy = "Blueprint v1 layer y=0 Stone Bricks: place 2 × Stone Bricks at world targets: World X= -1, Y= 0, Z= 2 — place Stone Bricks; World X= 3, Y= 0, Z= 4 — place Stone Bricks"
    assert autobuild.parse_target_coords(legacy) == [(-1, 0, 2), (3, 0, 4)]
    single = "World X= 7, Y= 8, Z= 9 — place Glass (window, layer y=1, blueprint v1)"
    assert autobuild.parse_target_coords(single) == [(7, 8, 9)]
    assert autobuild.parse_target_coords("") == []


def test_aim_angles_match_minecraft_yaw_and_pitch():
    from app import autobuild

    yaw, pitch = autobuild.aim_angles((0.0, 1.62, 0.0), (0.0, 1.0, 2.0))
    assert abs(yaw - 0.0) < 1e-6
    assert abs(pitch - math.degrees(math.atan2(0.62, 2.0))) < 1e-6
    # Looking west (-X) is yaw 90. Looking east (+X) is yaw -90.
    assert abs(autobuild.aim_angles((2.0, 1.62, 0.0), (0.0, 1.62, 0.0))[0] - 90.0) < 1e-6
    assert abs(autobuild.aim_angles((0.0, 1.62, 0.0), (2.0, 1.62, 0.0))[0] + 90.0) < 1e-6
    # North (-Z) is yaw 180 (or -180); pitch is 0 when the point is at eye height.
    north_yaw, north_pitch = autobuild.aim_angles((0.0, 1.62, 2.0), (0.0, 1.62, 0.0))
    assert abs(abs(north_yaw) - 180.0) < 1e-6
    assert abs(north_pitch) < 1e-6
    assert autobuild.wrap_angle(190.0) == -170.0


def test_ring_cells_surround_footprint_and_paths_are_shortest():
    from app import autobuild

    blocks = [(0, 0, 0), (2, 0, 2)]
    cells = autobuild.ring_cells(blocks)
    assert len(cells) == 16
    assert cells[0] == (-1, -1)
    assert (-1, -1) in cells and (3, -1) in cells and (3, 3) in cells and (-1, 3) in cells
    assert (0, 0) not in cells
    start = cells.index((-1, -1))
    end = cells.index((3, -1))
    path = autobuild.ring_path(cells, start, end)
    assert path[0] == (-1, -1) and path[-1] == (3, -1)
    assert len(path) == 5
    # Shortest way around the far side uses the other direction.
    far = autobuild.ring_path(cells, start, cells.index((3, 3)))
    assert len(far) == 9


def test_ground_layer_block_is_reachable_from_ring_top_face():
    from app import autobuild

    blocks = [(0, 0, 0), (1, 0, 0)]
    pose = {"x": -0.5, "y": -1.0, "z": 0.5, "yaw": -90.0, "pitch": 0.0}
    plan = autobuild.plan_placement(pose, (1, 0, 0), blocks, placed=[])
    assert "error" not in plan, plan
    assert plan["needs_jump"] is False
    assert plan["aim_point"] == (1.5, 0.0, 0.5)
    # The player already stands on the nearest ring cell, so no walk is needed.
    assert plan["waypoints"] == []
    # Pitch must look down toward the top face from the eye above the ground.
    assert plan["pitch"] > 0


def test_same_layer_side_face_of_placed_neighbor_is_used():
    from app import autobuild

    blocks = [(0, 0, 0), (0, 1, 0), (0, 1, 1)]
    placed = [(0, 0, 0), (0, 1, 0)]
    pose = {"x": -0.5, "y": -1.0, "z": 1.5, "yaw": -90.0, "pitch": 0.0}
    plan = autobuild.plan_placement(pose, (0, 1, 1), blocks, placed=placed)
    assert "error" not in plan, plan
    assert plan["needs_jump"] is False
    assert plan["aim_point"] == (0.5, 1.5, 1.0)


def test_layer_one_without_neighbor_uses_a_jump():
    from app import autobuild

    blocks = [(0, 0, 0), (0, 1, 0)]
    placed = [(0, 0, 0)]
    pose = {"x": -0.5, "y": -1.0, "z": 0.5, "yaw": -90.0, "pitch": 0.0}
    plan = autobuild.plan_placement(pose, (0, 1, 0), blocks, placed=placed)
    assert "error" not in plan, plan
    assert plan["needs_jump"] is True
    assert plan["aim_point"] == (0.5, 1.0, 0.5)


def test_higher_layer_without_support_face_reports_error():
    from app import autobuild

    blocks = [(0, 0, 0), (0, 1, 0), (0, 2, 0)]
    placed = [(0, 0, 0), (0, 1, 0)]
    pose = {"x": -0.5, "y": -1.0, "z": 0.5, "yaw": -90.0, "pitch": 0.0}
    plan = autobuild.plan_placement(pose, (0, 2, 0), blocks, placed=placed)
    assert plan == {"error": "no_stance"}
    # An already placed block is never planned again.
    assert autobuild.plan_placement(pose, (0, 1, 0), blocks, placed=placed) == {"error": "already_placed"}


def test_line_of_sight_detects_blocking_and_ignores_endpoint():
    from app import autobuild

    eye = (-0.5, 0.62, 0.5)
    point = (0.5, 0.0, 0.5)
    assert autobuild.line_of_sight(eye, point, []) is True
    # A block directly between the eye and the ground face blocks the view.
    assert autobuild.line_of_sight(eye, point, [(-1, 0, 0)]) is False


def test_auto_build_settings_api(paired):
    bad = paired.put("/api/v1/settings/auto-build", json={"enabled": True, "degrees_per_pixel": 0})
    assert bad.status_code == 422
    r = paired.put(
        "/api/v1/settings/auto-build",
        json={
            "enabled": True,
            "x": -0.5,
            "y": -1,
            "z": 0.5,
            "yaw": -90,
            "pitch": 0,
            "degrees_per_pixel": 1.0,
        },
    )
    assert r.status_code == 200, r.text
    cfg = r.json()["auto_build"]
    assert cfg["enabled"] is True and cfg["yaw"] == -90.0
    got = paired.get("/api/v1/controller/status").json()["auto_build"]
    assert got["enabled"] is True and got["degrees_per_pixel"] == 1.0
    assert paired.get("/api/v1/settings").json()["auto_build"]["enabled"] is True


def test_auto_build_job_walks_aims_and_places_with_two_approvals(paired, app):
    project = create_project(paired, mode="creative", footprint_w=3, footprint_d=3, height=3)
    pid = project["id"]
    r = paired.post(f"/api/v1/projects/{pid}/plan/generate")
    assert r.status_code == 200, r.text
    # A single flat layer of two blocks: every block is reachable from the ring.
    flat = [
        {"x": 0, "y": 0, "z": 0, "material_id": "stone_bricks", "role": "foundation"},
        {"x": 2, "y": 0, "z": 0, "material_id": "stone_bricks", "role": "foundation"},
    ]
    r = paired.put(
        f"/api/v1/projects/{pid}/blueprint",
        json={"dimensions": {"width": 3, "height": 3, "depth": 3}, "blocks": flat, "origin": {"x": 0, "y": 0, "z": 0}},
    )
    assert r.status_code == 200, r.text
    assert paired.post(f"/api/v1/projects/{pid}/plan/approve", json={}).status_code == 200
    calibrate(paired)
    r = paired.put(
        "/api/v1/settings/auto-build",
        json={"enabled": True, "x": -0.5, "y": -1.0, "z": 0.5, "yaw": -90.0, "pitch": 0.0, "degrees_per_pixel": 1.0},
    )
    assert r.status_code == 200, r.text

    with paired.websocket_connect("/api/v1/ws", headers=ws_headers(paired)) as ws:
        assert ws.receive_json()["type"] == "hello"
        r = paired.post(f"/api/v1/projects/{pid}/jobs")
        assert r.status_code == 200, r.text
        job = r.json()["job"]
        job_id = job["id"]
        assert job["auto_build_enabled"] is True
        approvals: list[str] = []
        final_job = None
        deadline = time.time() + 60
        while time.time() < deadline:
            st = paired.get("/api/v1/controller/status").json()
            if st["state"] == "waiting_approval" and st.get("pending_approval"):
                ap = st["pending_approval"]
                approvals.append(ap["title"])
                resp = paired.post(f"/api/v1/approvals/{ap['id']}/approve", json={"attestation_confirmed": True})
                assert resp.status_code == 200, resp.text
            final_job = paired.get(f"/api/v1/jobs/{job_id}").json()["job"]
            if final_job["status"] in ("completed", "failed", "stopped", "interrupted", "paused"):
                break
            time.sleep(0.03)

    assert final_job is not None
    assert final_job["status"] == "completed", final_job
    assert approvals == ["Confirm worksite & begin", "Auto-build: move player and place all blocks"], approvals
    assert final_job["verified_actions"] >= 4  # select block + 2 placements + inspection

    backend = app.state.controller.backend if hasattr(app.state, "controller") else None
    logs = paired.get(f"/api/v1/logs?project_id={pid}&limit=500").json()["logs"]
    assert any("Auto-build: walked to about" in entry["message"] for entry in logs)
    assert any("Auto-build approved" in entry["message"] for entry in logs)

    stored = paired.get(f"/api/v1/jobs/{job_id}").json()["job"]
    assert stored["status"] == "completed"
    # The saved job keeps the estimated pose and placed targets.
    raw_job = app.state.db.get_job(job_id)
    assert len(raw_job["auto_placed"]) == 2
    assert raw_job["auto_pose"]["x"] != -0.5 or raw_job["auto_pose"]["z"] != 0.5 or raw_job["auto_pose"]["yaw"] != -90.0
    assert backend is None or backend.placed_blocks >= 3
