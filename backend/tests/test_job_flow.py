"""FakeBackend job lifecycle tests: approvals, pause/resume, stop, disconnect, recovery."""
from __future__ import annotations

import time

from fastapi.testclient import TestClient

from conftest import ORIGIN, calibrate, create_project, fast_plan, make_app, pair, ws_headers


def _prepare_job(client, app, *, mode="creative", **project_overrides):
    project = create_project(client, mode=mode, **project_overrides)
    pid = project["id"]
    assert client.post(f"/api/v1/projects/{pid}/plan/generate").status_code == 200
    fast_plan(app, pid)
    r = client.post(f"/api/v1/projects/{pid}/plan/approve", json={})
    assert r.status_code == 200, r.text
    if mode == "creative":
        calibrate(client)
    return pid


def _wait_for(client, predicate, timeout=10.0, interval=0.05):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get("/api/v1/controller/status").json()
        if predicate(last):
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not met in {timeout}s; last status: {last}")


def _start(client, pid):
    r = client.post(f"/api/v1/projects/{pid}/jobs")
    assert r.status_code == 200, r.text
    return r.json()["job"]


def test_full_creative_job_completes_with_approvals(paired, app):
    pid = _prepare_job(paired, app)
    with paired.websocket_connect("/api/v1/ws", headers=ws_headers(paired)) as ws:
        assert ws.receive_json()["type"] == "hello"
        job = _start(paired, pid)
        job_id = job["id"]
        approvals = 0
        deadline = time.time() + 45
        final_job = None
        while time.time() < deadline:
            st = paired.get("/api/v1/controller/status").json()
            if st["state"] == "waiting_approval" and st.get("pending_approval"):
                ap = st["pending_approval"]
                r = paired.post(f"/api/v1/approvals/{ap['id']}/approve", json={"attestation_confirmed": True})
                assert r.status_code == 200, r.text
                approvals += 1
            final_job = paired.get(f"/api/v1/jobs/{job_id}").json()["job"]
            if final_job["status"] in ("completed", "failed", "stopped", "interrupted"):
                break
            time.sleep(0.04)
        assert final_job is not None
        assert final_job["status"] == "completed", final_job
        assert approvals >= 2, "expected worksite + placement approvals"
        assert final_job["verified_actions"] > 0

    detail = paired.get(f"/api/v1/projects/{pid}").json()
    plan = detail["plan"]
    executable = [s for s in plan["steps"] if s.get("action")]
    assert executable and all(s["status"] == "completed" for s in executable)
    assert plan["status"] == "approved"

    checkpoints = paired.get(f"/api/v1/projects/{pid}/checkpoints").json()["checkpoints"]
    assert checkpoints, "job should save checkpoints"
    logs = paired.get(f"/api/v1/logs?project_id={pid}&limit=500").json()["logs"]
    assert any("completed" in l["message"].lower() for l in logs)
    export = paired.get(f"/api/v1/logs/export?project_id={pid}&format=txt")
    assert export.status_code == 200
    assert "Minecraft Builder AI" in export.text or len(export.text) > 0


def test_pause_resume_and_emergency_stop(paired, app):
    pid = _prepare_job(paired, app)
    with paired.websocket_connect("/api/v1/ws", headers=ws_headers(paired)) as ws:
        ws.receive_json()
        job = _start(paired, pid)
        job_id = job["id"]
        _wait_for(paired, lambda s: s["state"] == "waiting_approval" and s.get("pending_approval"))

        r = paired.post(f"/api/v1/jobs/{job_id}/pause")
        assert r.status_code == 200, r.text
        assert r.json()["controller"]["state"] == "paused"
        assert paired.get(f"/api/v1/jobs/{job_id}").json()["job"]["status"] == "paused"

        r = paired.post(f"/api/v1/jobs/{job_id}/resume", json={"confirm": True})
        assert r.status_code == 200, r.text
        _wait_for(paired, lambda s: s["state"] in ("waiting_approval", "running"))

        r = paired.post("/api/v1/controller/stop")
        assert r.status_code == 200, r.text
        st = paired.get("/api/v1/controller/status").json()
        assert st["state"] == "stopped"
        assert st["held_inputs"] == {"keys": [], "buttons": []}
        assert paired.get(f"/api/v1/jobs/{job_id}").json()["job"]["status"] == "stopped"

        # Starting another job while latched must fail.
        assert paired.post(f"/api/v1/projects/{pid}/jobs").status_code == 409

        r = paired.post("/api/v1/controller/reset-stop")
        assert r.status_code == 200, r.text
        assert r.json()["state"] == "idle"


def test_browser_disconnect_pauses_job(paired, app):
    pid = _prepare_job(paired, app)
    with paired.websocket_connect("/api/v1/ws", headers=ws_headers(paired)) as ws:
        ws.receive_json()
        job = _start(paired, pid)
        job_id = job["id"]
        _wait_for(paired, lambda s: s["state"] == "waiting_approval" and s.get("pending_approval"))
    # Browser live link is now closed; the engine must pause after the grace period.
    st = _wait_for(paired, lambda s: s["state"] == "paused", timeout=6.0)
    assert "browser" in (st.get("pause_reason") or "").lower()
    assert paired.get(f"/api/v1/jobs/{job_id}").json()["job"]["status"] == "paused"

    # Reconnect and resume explicitly, then stop cleanly.
    with paired.websocket_connect("/api/v1/ws", headers=ws_headers(paired)) as ws:
        ws.receive_json()
        r = paired.post(f"/api/v1/jobs/{job_id}/resume", json={"confirm": True})
        assert r.status_code == 200, r.text
        paired.post("/api/v1/controller/stop")


def test_recovery_after_controller_restart(tmp_path):
    app1 = make_app(tmp_path)
    with TestClient(app1, base_url=ORIGIN) as c1:
        pair(c1)
        pid = _prepare_job(c1, app1)
        with c1.websocket_connect("/api/v1/ws", headers=ws_headers(c1)) as ws:
            ws.receive_json()
            job = _start(c1, pid)
            job_id = job["id"]
            _wait_for(c1, lambda s: s["state"] == "waiting_approval" and s.get("pending_approval"))
        # Close the browser link and let the engine pause (simulates the controller stopping mid-job).
        _wait_for(c1, lambda s: s["state"] == "paused", timeout=6.0)

    # New controller process with the same data folder.
    app2 = make_app(tmp_path)
    with TestClient(app2, base_url=ORIGIN) as c2:
        pair(c2)
        info = c2.get(f"/api/v1/jobs/{job_id}/recovery")
        assert info.status_code == 200, info.text
        body = info.json()
        assert body["requires_confirmation"] is True
        assert body["checkpoint"]["job_id"] == job_id
        assert body["unresolved"] == []

        refused = c2.post(f"/api/v1/jobs/{job_id}/recover", json={"confirm_world": False})
        assert refused.status_code == 400

        recovered = c2.post(f"/api/v1/jobs/{job_id}/recover", json={"confirm_world": True, "note": "checked fresh screenshot"})
        assert recovered.status_code == 200, recovered.text
        assert recovered.json()["controller"]["state"] == "paused"
        assert recovered.json()["job"]["status"] == "paused"
        assert recovered.json()["job"]["recovered_checkpoint_id"] == body["checkpoint"]["id"]
        # Recovery never auto-resumes.
        assert c2.get("/api/v1/controller/status").json()["state"] == "paused"
