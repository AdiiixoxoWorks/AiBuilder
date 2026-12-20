"""Pairing, session, CSRF, Origin and WebSocket authentication tests."""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from conftest import ORIGIN, PAIR_CODE, create_project, pair, ws_headers


def test_health_is_public_and_local_only(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["local_only"] is True


def test_unauthenticated_requests_rejected(client):
    assert client.get("/api/v1/projects").status_code == 401
    assert client.get("/api/v1/bootstrap").status_code == 401
    assert client.post("/api/v1/projects", json={"name": "x"}).status_code == 401
    assert client.get("/api/v1/session").json() == {"authenticated": False}


def test_pair_wrong_code_and_bad_origin(client):
    bad_origin = client.post("/api/v1/pair", json={"code": PAIR_CODE}, headers={"Origin": "http://evil.example"})
    assert bad_origin.status_code == 403
    wrong = client.post("/api/v1/pair", json={"code": "WRONG-CODE"}, headers={"Origin": ORIGIN})
    assert wrong.status_code == 401


def test_pair_rotates_code_and_creates_session(client, app):
    csrf = pair(client)
    assert csrf
    session = client.get("/api/v1/session").json()
    assert session["authenticated"] is True
    assert session["csrf_token"] == csrf
    # The old code is single-use.
    other = client.post("/api/v1/pair", json={"code": PAIR_CODE}, headers={"Origin": ORIGIN})
    assert other.status_code == 401


def test_csrf_required_for_mutations(paired):
    r = paired.post("/api/v1/projects", json={"name": "No CSRF"}, headers={"X-MCB-CSRF": "wrong"})
    assert r.status_code == 403
    r2 = paired.post("/api/v1/projects", json={"name": "No CSRF"}, headers={"X-MCB-CSRF": ""})
    assert r2.status_code == 403
    r3 = paired.post("/api/v1/projects", json={"name": "With CSRF"})
    assert r3.status_code == 200


def test_bad_origin_rejected_even_with_csrf(paired):
    r = paired.post("/api/v1/projects", json={"name": "Bad origin"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


def test_ws_requires_session_and_origin(client):
    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/api/v1/ws", headers={"Origin": ORIGIN}):
            pass
    assert exc.value.code == 4401

    pair(client)
    with pytest.raises(WebSocketDisconnect) as exc2:
        with client.websocket_connect("/api/v1/ws", headers={**ws_headers(client), "Origin": "http://evil.example"}):
            pass
    assert exc2.value.code == 4403


def test_ws_authorized_hello_and_ping(paired):
    with paired.websocket_connect("/api/v1/ws", headers=ws_headers(paired)) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello"
        ws.send_json({"type": "ping"})
        # Presence broadcast may arrive before pong; read until pong.
        for _ in range(5):
            msg = ws.receive_json()
            if msg["type"] == "pong":
                break
        else:
            pytest.fail("no pong received")


def test_unpair_revokes_session(paired):
    assert paired.post("/api/v1/unpair").status_code == 200
    assert paired.get("/api/v1/session").json() == {"authenticated": False}
    assert paired.get("/api/v1/projects").status_code == 401


def test_pairing_rate_limit(client):
    for _ in range(5):
        r = client.post("/api/v1/pair", json={"code": "WRONG-CODE"}, headers={"Origin": ORIGIN})
        assert r.status_code == 401
    blocked = client.post("/api/v1/pair", json={"code": PAIR_CODE}, headers={"Origin": ORIGIN})
    assert blocked.status_code == 429


def test_security_headers_present(paired):
    r = paired.get("/api/v1/health")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("referrer-policy") == "no-referrer"
    assert r.headers.get("cache-control") == "no-store"
    page = paired.get("/")
    assert "text/html" in page.headers.get("content-type", "")
    csp = page.headers.get("content-security-policy", "")
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
