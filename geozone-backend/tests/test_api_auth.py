"""认证模块集成测试（接口 2.1~2.4）：真实 PostgreSQL + Redis。"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.exceptions import AccountLocked, InvalidCredentials
from app.core.redis import get_redis_client, login_fail_key, login_rate_key
from app.schemas.auth import LoginRequest
from app.services.auth import AuthService


def _login_via_service(account: dict, password: str) -> object:
    with SessionLocal() as db:
        return AuthService.login(
            db,
            LoginRequest(username_or_email=account["username"], password=password),
        )


def test_register_returns_tokens_and_me(accounts):
    account = accounts.register(nickname="演示")
    body = account["tokens"]

    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == get_settings().access_token_ttl_minutes * 60
    assert body["access_token"]
    assert body["refresh_token"].startswith("rt_")
    assert body["user"]["username"] == account["username"]
    assert body["user"]["nickname"] == "演示"
    assert body["user"]["avatar_url"] is None

    resp = accounts.client.get("/api/v1/users/me", headers=accounts.auth_headers(account))
    assert resp.status_code == 200
    me = resp.json()
    assert me["username"] == account["username"]
    assert me["email"] == account["email"]
    assert me["nickname"] == "演示"
    assert me["avatar_url"] is None


def test_register_validation_and_conflicts(accounts):
    client = accounts.client

    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": "weak_user",
            "email": "weak_user@example.com",
            "password": "short1",
            "nickname": "x",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "PASSWORD_TOO_WEAK"

    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": "ab",
            "email": "ab@example.com",
            "password": "Passw0rd123",
            "nickname": "x",
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"

    account = accounts.register()
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": account["username"],
            "email": "another@example.com",
            "password": "Passw0rd123",
            "nickname": "dup",
        },
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "USERNAME_TAKEN"

    resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": "other_name_1",
            "email": account["email"].upper(),  # 邮箱大小写归一后再判重
            "password": "Passw0rd123",
            "nickname": "dup",
        },
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "EMAIL_TAKEN"


def test_login_and_refresh_rotation_with_replay_detection(accounts):
    account = accounts.register()
    client = accounts.client
    t1 = account["tokens"]

    login = accounts.login(account)
    assert login["refresh_token"] != t1["refresh_token"]

    # 轮换：旧 refresh 成功换新对
    rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": t1["refresh_token"]})
    assert rotated.status_code == 200, rotated.text
    t2 = rotated.json()
    assert t2["refresh_token"] != t1["refresh_token"]
    assert t2["access_token"]

    # 重放旧 refresh：判定泄漏 → 撤销全家桶
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": t1["refresh_token"]})
    assert replay.status_code == 401
    assert replay.json()["code"] == "REFRESH_TOKEN_REUSED"

    # 新 refresh 也已被全家桶撤销
    after = client.post("/api/v1/auth/refresh", json={"refresh_token": t2["refresh_token"]})
    assert after.status_code == 401
    assert after.json()["code"] == "REFRESH_TOKEN_REUSED"


def test_refresh_invalid_token(accounts):
    resp = accounts.client.post(
        "/api/v1/auth/refresh", json={"refresh_token": "rt_invalid_token_123456"}
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "REFRESH_TOKEN_INVALID"


def test_logout_invalidates_access_and_refresh(accounts):
    account = accounts.register()
    client = accounts.client
    tokens = account["tokens"]

    resp = client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert resp.status_code == 204
    assert resp.content == b""

    me = client.get(
        "/api/v1/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"}
    )
    assert me.status_code == 401
    assert me.json()["code"] == "UNAUTHORIZED"

    refreshed = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refreshed.status_code == 401


def test_missing_or_invalid_bearer_rejected(accounts):
    client = accounts.client
    resp = client.get("/api/v1/users/me")
    assert resp.status_code == 401
    assert resp.json()["code"] == "UNAUTHORIZED"

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": "Bearer not-a-jwt"},
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "UNAUTHORIZED"

    resp = client.get(
        "/api/v1/users/me",
        headers={"Authorization": "Basic dXNlcjpwYXNz"},
    )
    assert resp.status_code == 401


def test_login_lockout_after_five_failures(accounts):
    account = accounts.register()
    redis = get_redis_client()
    redis.delete(login_rate_key("testclient"))
    fail_key = login_fail_key(account["username"].lower())
    redis.delete(fail_key)

    for _ in range(4):
        with pytest.raises(InvalidCredentials):
            _login_via_service(account, "WrongPass1")

    # 第 5 次失败触发锁定
    with pytest.raises(AccountLocked):
        _login_via_service(account, "WrongPass1")
    assert redis.ttl(fail_key) > 0

    # 锁定期间即使密码正确也拒绝
    with pytest.raises(AccountLocked):
        _login_via_service(account, account["password"])

    # 清掉计数后可正常登录
    redis.delete(fail_key)
    login = _login_via_service(account, account["password"])
    assert login.refresh_token.startswith("rt_")


def test_login_rate_limited_per_ip(accounts):
    client = accounts.client

    recorder: Callable[..., bool] = lambda body: body in {"INVALID_CREDENTIALS", "ACCOUNT_LOCKED"}  # noqa: E731
    for _ in range(5):
        resp = client.post(
            "/api/v1/auth/login",
            json={"username_or_email": "nobody_here", "password": "WrongPass1"},
        )
        assert resp.status_code in (401, 423)
        assert recorder(resp.json()["code"])

    resp = client.post(
        "/api/v1/auth/login",
        json={"username_or_email": "nobody_here", "password": "WrongPass1"},
    )
    assert resp.status_code == 429
    assert resp.json()["code"] == "RATE_LIMITED"
    assert resp.headers.get("Retry-After")
