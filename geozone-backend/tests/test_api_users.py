"""用户模块集成测试（接口 3.1~3.3）。"""

from __future__ import annotations

import uuid


def test_update_me_nickname_and_avatar(accounts):
    account = accounts.register(nickname="旧昵称")
    headers = accounts.auth_headers(account)
    client = accounts.client

    resp = client.patch("/api/v1/users/me", headers=headers, json={"nickname": "新昵称"})
    assert resp.status_code == 200
    assert resp.json()["nickname"] == "新昵称"
    assert resp.json()["email"] == account["email"]

    resp = client.patch(
        "/api/v1/users/me",
        headers=headers,
        json={"avatar_attachment_id": str(uuid.uuid4())},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"

    resp = client.patch(
        "/api/v1/users/me",
        headers=headers,
        json={"avatar_attachment_id": None},
    )
    assert resp.status_code == 200
    assert resp.json()["avatar_url"] is None


def test_delete_account_requires_password_and_confirm_text(accounts):
    account = accounts.register()
    headers = accounts.auth_headers(account)
    client = accounts.client

    resp = client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": account["password"], "confirm_text": "delete"},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"

    resp = client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": "WrongPass1", "confirm_text": "DELETE"},
    )
    assert resp.status_code == 401
    assert resp.json()["code"] == "INVALID_CREDENTIALS"

    resp = client.request(
        "DELETE",
        "/api/v1/users/me",
        headers=headers,
        json={"password": account["password"], "confirm_text": "DELETE"},
    )
    assert resp.status_code == 204

    # 注销后当前 access 立即失效（jti 黑名单）
    me = client.get("/api/v1/users/me", headers=headers)
    assert me.status_code == 401

    # 软删除后无法再次登录
    login = client.post(
        "/api/v1/auth/login",
        json={"username_or_email": account["username"], "password": account["password"]},
    )
    assert login.status_code == 401
    assert login.json()["code"] == "INVALID_CREDENTIALS"
