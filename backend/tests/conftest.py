"""Shared pytest fixtures. All tests use the watermarked FakeBackend and a temp data folder."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.automation.fake import FakeBackend  # noqa: E402
from app.config import AppConfig  # noqa: E402
from app.main import create_app  # noqa: E402

ORIGIN = "http://localhost:8765"
PAIR_CODE = "TEST-CODE"


def make_app(tmp_path: Path, **overrides):
    cfg = AppConfig(
        data_dir=tmp_path,
        frontend_dist=tmp_path / "dist",
        port=8765,
        pairing_code=PAIR_CODE,
        ws_grace_seconds=0.4,
        backend="fake",
        **overrides,
    )
    return create_app(cfg, backend=FakeBackend(), start_hotkey=False)


@pytest.fixture
def app(tmp_path):
    return make_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


def pair(client) -> str:
    r = client.post(
        "/api/v1/pair",
        json={"code": PAIR_CODE, "device_name": "pytest"},
        headers={"Origin": ORIGIN},
    )
    assert r.status_code == 200, r.text
    csrf = r.json()["csrf_token"]
    client.headers.update({"X-MCB-CSRF": csrf, "Origin": ORIGIN})
    return csrf


@pytest.fixture
def paired(client):
    pair(client)
    return client


def create_project(client, **overrides) -> dict:
    body = {
        "name": "Test Hut",
        "description": "A small oak hut with a door and a window.",
        "mode": "creative",
        "footprint_w": 3,
        "footprint_d": 3,
        "height": 3,
        "style": "japanese",
        "complexity": "balanced",
    }
    body.update(overrides)
    r = client.post("/api/v1/projects", json=body)
    assert r.status_code == 200, r.text
    return r.json()["project"]


def ws_headers(client) -> dict:
    return {"Origin": ORIGIN, "Cookie": f"mcb_session={client.cookies.get('mcb_session')}"}


def fast_plan(app, project_id: str) -> dict:
    """Reduce every step repeat to 1 so a full FakeBackend job finishes quickly."""
    raw = app.state.db.get_project_plan(project_id)
    assert raw, "plan missing"
    for step in raw["steps"]:
        step["repeat"] = 1
    app.state.db.save_plan(raw)
    return raw


def calibrate(client) -> None:
    for name, x, y in (("creative_search", 0.42, 0.16), ("creative_first_result", 0.2, 0.32)):
        r = client.put("/api/v1/settings/calibration", json={"name": name, "x": x, "y": y})
        assert r.status_code == 200, r.text
