from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.exceptions import ObjectVersionConflict, register_exception_handlers


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_version(client):
    resp = client.get("/api/v1/version")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"version", "commit", "env"}


def test_request_id_header_and_echo(client):
    resp = client.get("/healthz")
    assert resp.headers.get("X-Request-ID")
    resp2 = client.get("/healthz", headers={"X-Request-ID": "fixed-rid-1"})
    assert resp2.headers["X-Request-ID"] == "fixed-rid-1"


def test_unknown_route_returns_error_envelope(client):
    resp = client.get("/api/v1/definitely-not-exists")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == "NOT_FOUND"
    assert "message" in body and "request_id" in body and "details" in body


def test_app_error_and_validation_envelope():
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/boom")
    def boom():
        raise ObjectVersionConflict(details={"latest_version": 5})

    @test_app.get("/validate")
    def validate(n: int):
        return {"n": n}

    c = TestClient(test_app, raise_server_exceptions=False)

    resp = c.get("/boom")
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "OBJECT_VERSION_CONFLICT"
    assert body["details"] == {"latest_version": 5}
    assert body["request_id"] == "-"  # 未挂 RequestID 中间件时的默认值

    resp2 = c.get("/validate?n=abc")
    assert resp2.status_code == 422
    assert resp2.json()["code"] == "VALIDATION_ERROR"
    assert "errors" in resp2.json()["details"]
