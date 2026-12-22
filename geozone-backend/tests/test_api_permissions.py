"""分享与权限 ACL（16.x）集成测试：ACL CRUD、权限生效与资源类型/错误分支。"""

from __future__ import annotations

import uuid

PLOT = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.0]]],
}
REGION = {
    "type": "Polygon",
    "coordinates": [[[119.9, 29.9], [120.4, 29.9], [120.4, 30.4], [119.9, 30.4], [119.9, 29.9]]],
}


def _personal_workspace(accounts, headers: dict[str, str]) -> dict:
    resp = accounts.client.get("/api/v1/workspaces", headers=headers)
    assert resp.status_code == 200, resp.text
    return next(item for item in resp.json()["items"] if item["type"] == "personal")


def _setup_project(accounts, prefix: str = "pm") -> tuple[dict, dict[str, str], str, str]:
    owner = accounts.register(prefix=prefix)
    client = accounts.client
    headers = accounts.auth_headers(owner)
    ws = _personal_workspace(accounts, headers)
    project = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws["id"], "name": "共享项目"},
    )
    assert project.status_code == 201, project.text
    pid = project.json()["id"]
    obj_type = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "poi", "name": "地点", "geometry_kind": "polygon", "attributes": []},
    )
    assert obj_type.status_code == 201, obj_type.text
    return owner, headers, pid, obj_type.json()["id"]


def _grant(client, headers, resource_type: str, resource_id: str, body: dict):
    return client.post(
        f"/api/v1/resources/{resource_type}/{resource_id}/permissions",
        headers=headers,
        json=body,
    )


def test_project_acl_grant_list_revoke_and_effective_permissions(accounts):
    client = accounts.client
    owner, headers, pid, _type_id = _setup_project(accounts, "pa")
    grantee = accounts.register(prefix="pb")
    grantee_headers = accounts.auth_headers(grantee)
    outsider = accounts.register(prefix="pc")
    outsider_headers = accounts.auth_headers(outsider)

    # 未被授权：对象不可见，也不能查看 ACL
    assert client.get(f"/api/v1/projects/{pid}", headers=grantee_headers).status_code == 403
    assert (
        client.get(
            f"/api/v1/resources/project/{pid}/permissions", headers=grantee_headers
        ).status_code
        == 403
    )

    # 空列表
    listed = client.get(f"/api/v1/resources/project/{pid}/permissions", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json() == []

    # 授权 user view -> 201，字段完整
    granted = _grant(
        client,
        headers,
        "project",
        pid,
        {"grantee_type": "user", "grantee_id": grantee["id"], "level": "view"},
    )
    assert granted.status_code == 201, granted.text
    view_perm = granted.json()
    assert set(view_perm) == {
        "id",
        "resource_type",
        "resource_id",
        "grantee_type",
        "grantee_id",
        "grantee_name",
        "level",
        "created_by",
        "created_at",
    }
    assert view_perm["resource_type"] == "project"
    assert view_perm["resource_id"] == pid
    assert view_perm["grantee_type"] == "user"
    assert view_perm["grantee_id"] == grantee["id"]
    assert view_perm["grantee_name"] == "测试用户"
    assert view_perm["level"] == "view"
    assert view_perm["created_by"] == owner["id"]

    # 同 grantee 同 level 重复授权：409 PERMISSION_REDUNDANT
    duplicated = _grant(
        client,
        headers,
        "project",
        pid,
        {"grantee_type": "user", "grantee_id": grantee["id"], "level": "view"},
    )
    assert duplicated.status_code == 409
    assert duplicated.json()["code"] == "PERMISSION_REDUNDANT"

    # view 生效：可读不可写；无权管理 ACL
    detail = client.get(f"/api/v1/projects/{pid}", headers=grantee_headers)
    assert detail.status_code == 200
    assert detail.json()["role"] == "viewer"
    assert (
        client.post(
            f"/api/v1/projects/{pid}/regions",
            headers=grantee_headers,
            json={"name": "越权区域", "geometry": REGION},
        ).status_code
        == 403
    )
    assert (
        _grant(
            client,
            grantee_headers,
            "project",
            pid,
            {"grantee_type": "public", "level": "view"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/permissions/{view_perm['id']}", headers=grantee_headers
        ).status_code
        == 403
    )

    # 追加不同 level（edit）：允许；授予后具备编辑能力（项目改信息仍要求 manage）
    edit_resp = _grant(
        client,
        headers,
        "project",
        pid,
        {"grantee_type": "user", "grantee_id": grantee["id"], "level": "edit"},
    )
    assert edit_resp.status_code == 201, edit_resp.text
    edit_perm = edit_resp.json()
    assert edit_perm["level"] == "edit"
    detail = client.get(f"/api/v1/projects/{pid}", headers=grantee_headers)
    assert detail.json()["role"] == "editor"
    created_region = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=grantee_headers,
        json={"name": "协作区域", "geometry": REGION},
    )
    assert created_region.status_code == 201, created_region.text
    listed = client.get(f"/api/v1/resources/project/{pid}/permissions", headers=headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [view_perm["id"], edit_perm["id"]]

    # 撤销 view 后 edit 仍生效；撤销 edit 后失去访问
    assert client.delete(f"/api/v1/permissions/{view_perm['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/projects/{pid}", headers=grantee_headers).status_code == 200
    assert client.delete(f"/api/v1/permissions/{edit_perm['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/projects/{pid}", headers=grantee_headers).status_code == 403

    # 重复删除同一权限：404 NOT_FOUND
    missing = client.delete(f"/api/v1/permissions/{edit_perm['id']}", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    # public 授权：userC 获得 view；重复 public 授权仍能识别为重复（NULL 唯一约束陷阱）
    public_resp = _grant(
        client, headers, "project", pid, {"grantee_type": "public", "level": "view"}
    )
    assert public_resp.status_code == 201, public_resp.text
    public_perm = public_resp.json()
    assert public_perm["grantee_type"] == "public"
    assert public_perm["grantee_id"] is None
    assert public_perm["grantee_name"] is None
    public_dup = _grant(
        client, headers, "project", pid, {"grantee_type": "public", "level": "view"}
    )
    assert public_dup.status_code == 409
    assert public_dup.json()["code"] == "PERMISSION_REDUNDANT"
    assert client.get(f"/api/v1/projects/{pid}", headers=outsider_headers).status_code == 200
    assert client.delete(f"/api/v1/permissions/{public_perm['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/projects/{pid}", headers=outsider_headers).status_code == 403

    # workspace 授权：授权给 grantee 的个人工作空间，其成员获得访问
    grantee_ws = _personal_workspace(accounts, grantee_headers)
    ws_resp = _grant(
        client,
        headers,
        "project",
        pid,
        {"grantee_type": "workspace", "grantee_id": grantee_ws["id"], "level": "view"},
    )
    assert ws_resp.status_code == 201, ws_resp.text
    assert ws_resp.json()["grantee_name"] == grantee_ws["name"]
    assert client.get(f"/api/v1/projects/{pid}", headers=grantee_headers).status_code == 200

    # 参数校验与错误分支
    assert (
        _grant(client, headers, "project", pid, {"grantee_type": "user", "level": "view"}).status_code
        == 422
    )
    assert (
        _grant(
            client,
            headers,
            "project",
            pid,
            {
                "grantee_type": "public",
                "grantee_id": grantee["id"],
                "level": "view",
            },
        ).status_code
        == 422
    )
    assert (
        _grant(
            client,
            headers,
            "project",
            pid,
            {"grantee_type": "user", "grantee_id": grantee["id"], "level": "owner"},
        ).status_code
        == 422
    )
    bad_user = _grant(
        client,
        headers,
        "project",
        pid,
        {"grantee_type": "user", "grantee_id": str(uuid.uuid4()), "level": "view"},
    )
    assert bad_user.status_code == 404
    assert bad_user.json()["code"] == "GRANTEE_NOT_FOUND"
    bad_ws = _grant(
        client,
        headers,
        "project",
        pid,
        {"grantee_type": "workspace", "grantee_id": str(uuid.uuid4()), "level": "view"},
    )
    assert bad_ws.status_code == 404
    assert bad_ws.json()["code"] == "GRANTEE_NOT_FOUND"
    assert (
        client.get(f"/api/v1/resources/space/{pid}/permissions", headers=headers).status_code
        == 422
    )
    assert (
        client.get(
            f"/api/v1/resources/project/{uuid.uuid4()}/permissions", headers=headers
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/permissions/{uuid.uuid4()}", headers=headers).status_code == 404
    )


def test_region_layer_object_acl_manage_and_inheritance(accounts):
    client = accounts.client
    owner, headers, pid, type_id = _setup_project(accounts, "qa")
    grantee = accounts.register(prefix="qb")
    grantee_headers = accounts.auth_headers(grantee)
    viewer = accounts.register(prefix="qc")
    viewer_headers = accounts.auth_headers(viewer)

    layer_resp = client.post(
        f"/api/v1/projects/{pid}/layers", headers=headers, json={"name": "默认图层"}
    )
    assert layer_resp.status_code == 201, layer_resp.text
    layer_id = layer_resp.json()["id"]
    region_resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "东区", "geometry": REGION},
    )
    assert region_resp.status_code == 201, region_resp.text
    region_id = region_resp.json()["id"]

    def create_object(name: str, **extra) -> str:
        body = {"object_type_id": type_id, "name": name, "geometry": PLOT, **extra}
        resp = client.post(f"/api/v1/projects/{pid}/objects", headers=headers, json=body)
        assert resp.status_code == 201, resp.text
        return resp.json()["id"]

    obj_plain = create_object("独立对象")
    obj_region = create_object("区域对象", region_id=region_id)
    obj_layer = create_object("图层对象", layer_id=layer_id)
    assert client.get(f"/api/v1/objects/{obj_plain}", headers=grantee_headers).status_code == 403

    # 区域 manage 授权：grantee 可管理区域 ACL，并能把 view 转授给 viewer
    region_grant = _grant(
        client,
        headers,
        "region",
        region_id,
        {"grantee_type": "user", "grantee_id": grantee["id"], "level": "manage"},
    )
    assert region_grant.status_code == 201, region_grant.text
    assert region_grant.json()["resource_type"] == "region"
    region_list = client.get(
        f"/api/v1/resources/region/{region_id}/permissions", headers=grantee_headers
    )
    assert region_list.status_code == 200
    assert [item["grantee_id"] for item in region_list.json()] == [grantee["id"]]

    region_view = _grant(
        client,
        grantee_headers,
        "region",
        region_id,
        {"grantee_type": "user", "grantee_id": viewer["id"], "level": "view"},
    )
    assert region_view.status_code == 201, region_view.text
    # 区域 ACL view 被区域内对象继承
    assert client.get(f"/api/v1/objects/{obj_region}", headers=viewer_headers).status_code == 200
    assert client.get(f"/api/v1/objects/{obj_plain}", headers=viewer_headers).status_code == 403
    # 区域 manage 不等于项目可读
    assert client.get(f"/api/v1/projects/{pid}", headers=grantee_headers).status_code == 403
    assert (
        client.get(
            f"/api/v1/resources/region/{region_id}/permissions", headers=viewer_headers
        ).status_code
        == 403
    )

    # 项目 owner 也能管理区域 ACL：撤销 viewer 的授权
    revoked = client.delete(
        f"/api/v1/permissions/{region_view.json()['id']}", headers=headers
    )
    assert revoked.status_code == 204
    assert client.get(f"/api/v1/objects/{obj_region}", headers=viewer_headers).status_code == 403

    # 图层 manage 授权 + view 继承到图层对象
    layer_grant = _grant(
        client,
        headers,
        "layer",
        layer_id,
        {"grantee_type": "user", "grantee_id": grantee["id"], "level": "manage"},
    )
    assert layer_grant.status_code == 201, layer_grant.text
    layer_view = _grant(
        client,
        grantee_headers,
        "layer",
        layer_id,
        {"grantee_type": "user", "grantee_id": viewer["id"], "level": "view"},
    )
    assert layer_view.status_code == 201, layer_view.text
    assert client.get(f"/api/v1/objects/{obj_layer}", headers=viewer_headers).status_code == 200
    assert client.get(f"/api/v1/objects/{obj_plain}", headers=viewer_headers).status_code == 403

    # 对象 ACL：edit 可改对象但不可管理 ACL；manage 可转授与撤销
    obj_edit = _grant(
        client,
        headers,
        "object",
        obj_plain,
        {"grantee_type": "user", "grantee_id": viewer["id"], "level": "edit"},
    )
    assert obj_edit.status_code == 201, obj_edit.text
    obj_detail = client.get(f"/api/v1/objects/{obj_plain}", headers=viewer_headers)
    assert obj_detail.status_code == 200
    version = obj_detail.json()["version"]
    patched = client.patch(
        f"/api/v1/objects/{obj_plain}",
        headers=viewer_headers,
        json={"name": "查看者改名", "expected_version": version},
    )
    assert patched.status_code == 200, patched.text
    assert (
        client.get(
            f"/api/v1/resources/object/{obj_plain}/permissions", headers=viewer_headers
        ).status_code
        == 403
    )

    obj_manage = _grant(
        client,
        headers,
        "object",
        obj_plain,
        {"grantee_type": "user", "grantee_id": viewer["id"], "level": "manage"},
    )
    assert obj_manage.status_code == 201, obj_manage.text
    obj_list = client.get(
        f"/api/v1/resources/object/{obj_plain}/permissions", headers=viewer_headers
    )
    assert obj_list.status_code == 200
    assert {item["level"] for item in obj_list.json()} == {"edit", "manage"}
    obj_view = _grant(
        client,
        viewer_headers,
        "object",
        obj_plain,
        {"grantee_type": "user", "grantee_id": grantee["id"], "level": "view"},
    )
    assert obj_view.status_code == 201, obj_view.text
    assert client.get(f"/api/v1/objects/{obj_plain}", headers=grantee_headers).status_code == 200
    assert (
        _grant(
            client,
            grantee_headers,
            "object",
            obj_plain,
            {"grantee_type": "public", "level": "view"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/permissions/{obj_view.json()['id']}", headers=viewer_headers
        ).status_code
        == 204
    )
    assert client.get(f"/api/v1/objects/{obj_plain}", headers=grantee_headers).status_code == 403
