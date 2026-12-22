"""工作空间与成员模块集成测试（接口 4.9~4.12）。"""

from __future__ import annotations

import uuid


def test_workspace_list_and_team_creation(accounts):
    account = accounts.register(nickname="甲")
    headers = accounts.auth_headers(account)
    client = accounts.client

    resp = client.get("/api/v1/workspaces", headers=headers)
    assert resp.status_code == 200
    page = resp.json()
    assert page["total"] == 1
    personal = page["items"][0]
    assert personal["type"] == "personal"
    assert personal["role"] == "owner"
    assert personal["member_count"] == 1
    assert personal["name"].endswith("的空间")

    resp = client.post("/api/v1/workspaces", headers=headers, json={"name": "团队一"})
    assert resp.status_code == 201
    team = resp.json()
    assert team["type"] == "team"
    assert team["role"] == "owner"
    assert team["member_count"] == 1

    resp = client.get("/api/v1/workspaces", headers=headers)
    assert resp.json()["total"] == 2

    # 个人空间不支持成员管理；成员列表返回所有者本人
    resp = client.get(f"/api/v1/workspaces/{personal['id']}/members", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["total"] == 1
    assert resp.json()["items"][0]["role"] == "owner"

    resp = client.post(
        f"/api/v1/workspaces/{personal['id']}/members",
        headers=headers,
        json={"username_or_email": "someone", "role": "editor"},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"


def test_team_member_management_flow(accounts):
    owner = accounts.register(nickname="甲")
    member = accounts.register(nickname="乙")
    outsider = accounts.register(nickname="丙")
    client = accounts.client

    team = client.post(
        "/api/v1/workspaces",
        headers=accounts.auth_headers(owner),
        json={"name": "项目团队"},
    ).json()
    ws_id = team["id"]

    # 通过邮箱邀请（含大小写）
    resp = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=accounts.auth_headers(owner),
        json={"username_or_email": member["email"].upper(), "role": "viewer"},
    )
    assert resp.status_code == 201, resp.text
    added = resp.json()
    assert added["user_id"] == member["id"]
    assert added["role"] == "viewer"
    assert added["username"] == member["username"]

    # 重复邀请 / 用户不存在
    resp = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=accounts.auth_headers(owner),
        json={"username_or_email": member["username"], "role": "editor"},
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "PERMISSION_REDUNDANT"

    resp = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=accounts.auth_headers(owner),
        json={"username_or_email": "no_such_user_xyz", "role": "editor"},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "GRANTEE_NOT_FOUND"

    # 成员可见空间与成员列表
    resp = client.get("/api/v1/workspaces", headers=accounts.auth_headers(member))
    assert resp.json()["total"] == 2
    roles = {item["id"]: item["role"] for item in resp.json()["items"]}
    assert roles[ws_id] == "viewer"

    resp = client.get(
        f"/api/v1/workspaces/{ws_id}/members", headers=accounts.auth_headers(member)
    )
    assert resp.status_code == 200
    assert resp.json()["total"] == 2

    # 非成员 / 非 owner 的写操作拒绝
    resp = client.get(
        f"/api/v1/workspaces/{ws_id}/members", headers=accounts.auth_headers(outsider)
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "FORBIDDEN"

    resp = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=accounts.auth_headers(member),
        json={"username_or_email": outsider["username"], "role": "viewer"},
    )
    assert resp.status_code == 403

    # 改角色
    resp = client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{member['id']}",
        headers=accounts.auth_headers(owner),
        json={"role": "editor"},
    )
    assert resp.status_code == 200
    assert resp.json()["role"] == "editor"

    # owner 自身不可降级/移除
    resp = client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{owner['id']}",
        headers=accounts.auth_headers(owner),
        json={"role": "viewer"},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"

    resp = client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{owner['id']}",
        headers=accounts.auth_headers(owner),
    )
    assert resp.status_code == 422

    # 移除成员：其失去空间访问权
    resp = client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{member['id']}",
        headers=accounts.auth_headers(owner),
    )
    assert resp.status_code == 204

    resp = client.get(
        f"/api/v1/workspaces/{ws_id}/members", headers=accounts.auth_headers(member)
    )
    assert resp.status_code == 403

    resp = client.get("/api/v1/workspaces", headers=accounts.auth_headers(member))
    assert resp.json()["total"] == 1

    # 不存在的空间
    resp = client.get(
        f"/api/v1/workspaces/{uuid.uuid4()}/members",
        headers=accounts.auth_headers(owner),
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"
