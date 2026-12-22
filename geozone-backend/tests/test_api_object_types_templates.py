"""对象类型/字段定义（7.1~7.4）与模板（7.5~7.7）集成测试。"""

from __future__ import annotations

import uuid

from geoalchemy2.elements import WKTElement

from app.core.database import SessionLocal
from app.models.map import (
    AttributeDefinition,
    MapObject,
    MapTemplate,
    ObjectType,
)


def _setup_project(accounts, prefix: str) -> tuple[dict, str, str]:
    account = accounts.register(prefix=prefix)
    client = accounts.client
    headers = accounts.auth_headers(account)
    ws_resp = client.get("/api/v1/workspaces", headers=headers)
    ws_id = next(i["id"] for i in ws_resp.json()["items"] if i["type"] == "personal")
    proj_resp = client.post(
        "/api/v1/projects", headers=headers, json={"workspace_id": ws_id, "name": "测试项目"}
    )
    assert proj_resp.status_code == 201, proj_resp.text
    return account, ws_id, proj_resp.json()["id"]


def _seed_object(project_id: uuid.UUID, owner_id: uuid.UUID, type_id: uuid.UUID) -> uuid.UUID:
    with SessionLocal() as db:
        obj = MapObject(
            project_id=project_id,
            object_type_id=type_id,
            name="引用对象",
            geom=WKTElement("POINT(120.05 30.05)", srid=4326),
            owner_id=owner_id,
            status="draft",
            visibility="private",
        )
        db.add(obj)
        db.commit()
        return obj.id


def test_object_type_crud_schema_version_and_validations(accounts):
    account, _, pid = _setup_project(accounts, "ot")
    client = accounts.client
    headers = accounts.auth_headers(account)

    assert client.get(f"/api/v1/projects/{pid}/object-types", headers=headers).json() == []

    resp = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": "farm_plot",
            "name": "农田",
            "geometry_kind": "polygon",
            "attributes": [
                {
                    "key": "crop",
                    "label": "作物",
                    "field_type": "text",
                    "searchable": True,
                },
                {"key": "area", "label": "面积", "field_type": "number"},
            ],
        },
    )
    assert resp.status_code == 201, resp.text
    obj_type = resp.json()
    assert obj_type["project_id"] == pid
    assert obj_type["code"] == "farm_plot"
    assert obj_type["is_system"] is False
    assert obj_type["icon"] is None
    attrs = {a["key"]: a for a in obj_type["attributes"]}
    assert set(attrs) == {"crop", "area"}
    assert attrs["crop"]["searchable"] is True
    assert attrs["crop"]["schema_version"] == 1
    assert attrs["area"]["options"] is None and attrs["area"]["default_value"] is None
    type_id = obj_type["id"]
    crop_id = attrs["crop"]["id"]

    # 创建校验
    dup_code = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "farm_plot", "name": "重复", "geometry_kind": "polygon"},
    )
    assert dup_code.status_code == 422
    assert dup_code.json()["code"] == "VALIDATION_ERROR"

    bad_code = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "1bad", "name": "坏 code", "geometry_kind": "point"},
    )
    assert bad_code.status_code == 422
    assert bad_code.json()["code"] == "VALIDATION_ERROR"

    bad_key = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": "bad_key_type",
            "name": "坏字段",
            "geometry_kind": "point",
            "attributes": [{"key": "Crop", "label": "作物", "field_type": "text"}],
        },
    )
    assert bad_key.status_code == 422
    assert bad_key.json()["code"] == "VALIDATION_ERROR"

    dup_key = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": "dup_key_type",
            "name": "重复字段",
            "geometry_kind": "point",
            "attributes": [
                {"key": "a", "label": "A", "field_type": "text"},
                {"key": "a", "label": "A2", "field_type": "text"},
            ],
        },
    )
    assert dup_key.status_code == 422
    assert dup_key.json()["code"] == "VALIDATION_ERROR"

    bad_searchable = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": "bad_search",
            "name": "坏检索",
            "geometry_kind": "point",
            "attributes": [
                {"key": "n", "label": "数", "field_type": "number", "searchable": True}
            ],
        },
    )
    assert bad_searchable.status_code == 422
    assert bad_searchable.json()["code"] == "VALIDATION_ERROR"

    bad_kind = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "bad_kind", "name": "坏几何", "geometry_kind": "circle"},
    )
    assert bad_kind.status_code == 422
    assert bad_kind.json()["code"] == "VALIDATION_ERROR"

    # 基本信息直接修改
    resp = client.patch(
        f"/api/v1/object-types/{type_id}",
        headers=headers,
        json={"name": "农田地块", "icon": "field", "geometry_kind": "any"},
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "农田地块"
    assert resp.json()["icon"] == "field"
    assert resp.json()["geometry_kind"] == "any"

    # label/options 可直接修改，schema_version 不变
    resp = client.patch(
        f"/api/v1/object-types/{type_id}",
        headers=headers,
        json={
            "attributes": [
                {"id": crop_id, "label": "作物名称", "options": ["rice", "wheat"]}
            ]
        },
    )
    assert resp.status_code == 200
    crop = next(a for a in resp.json()["attributes"] if a["id"] == crop_id)
    assert crop["label"] == "作物名称"
    assert crop["options"] == ["rice", "wheat"]
    assert crop["schema_version"] == 1

    # 结构性修改未 bump → 422，且未生效
    resp = client.patch(
        f"/api/v1/object-types/{type_id}",
        headers=headers,
        json={"attributes": [{"id": crop_id, "field_type": "enum_single", "required": True}]},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"
    listed = client.get(f"/api/v1/projects/{pid}/object-types", headers=headers).json()
    crop_now = next(a for a in listed[0]["attributes"] if a["id"] == crop_id)
    assert crop_now["field_type"] == "text" and crop_now["required"] is False

    # 结构性修改 + bump → schema_version+1
    resp = client.patch(
        f"/api/v1/object-types/{type_id}",
        headers=headers,
        json={
            "bump_schema_version": True,
            "attributes": [
                {
                    "id": crop_id,
                    "key": "crop_name",
                    "field_type": "enum_single",
                    "required": True,
                    "default_value": "rice",
                }
            ],
        },
    )
    assert resp.status_code == 200
    crop = next(a for a in resp.json()["attributes"] if a["id"] == crop_id)
    assert crop["key"] == "crop_name"
    assert crop["field_type"] == "enum_single"
    assert crop["required"] is True
    assert crop["default_value"] == "rice"
    assert crop["schema_version"] == 2

    # 追加新字段（无需 bump）
    resp = client.patch(
        f"/api/v1/object-types/{type_id}",
        headers=headers,
        json={
            "attributes": [
                {"key": "note", "label": "备注", "field_type": "longtext"},
                {"key": "crop_owner", "label": "承包人", "field_type": "phone"},
            ]
        },
    )
    assert resp.status_code == 200
    attrs_now = {a["key"]: a for a in resp.json()["attributes"]}
    assert set(attrs_now) == {"crop_name", "area", "note", "crop_owner"}
    assert attrs_now["note"]["schema_version"] == 1

    # 追加重复 key / 修改不存在的字段
    resp = client.patch(
        f"/api/v1/object-types/{type_id}",
        headers=headers,
        json={"attributes": [{"key": "note", "label": "重复", "field_type": "text"}]},
    )
    assert resp.status_code == 422
    resp = client.patch(
        f"/api/v1/object-types/{type_id}",
        headers=headers,
        json={"attributes": [{"id": str(uuid.uuid4()), "label": "不存在"}]},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"

    # 他人无权访问/修改
    other = accounts.register(prefix="ox")
    other_headers = accounts.auth_headers(other)
    assert (
        client.get(f"/api/v1/projects/{pid}/object-types", headers=other_headers).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/object-types",
            headers=other_headers,
            json={"code": "steal", "name": "越权", "geometry_kind": "point"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/object-types/{type_id}", headers=other_headers, json={"name": "越权"}
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/object-types/{type_id}", headers=other_headers).status_code
        == 403
    )


def test_object_type_delete_guards_platform_and_editor_permission(accounts):
    account, _, pid = _setup_project(accounts, "od")
    client = accounts.client
    headers = accounts.auth_headers(account)
    owner_id = uuid.UUID(account["id"])

    created = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": "poi",
            "name": "地点",
            "geometry_kind": "point",
            "attributes": [{"key": "label", "label": "名称", "field_type": "text"}],
        },
    ).json()
    type_id = created["id"]
    type_uuid = uuid.UUID(type_id)

    # 有对象引用不可删
    obj_id = _seed_object(uuid.UUID(pid), owner_id, type_uuid)
    resp = client.delete(f"/api/v1/object-types/{type_id}", headers=headers)
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"
    assert "引用" in resp.json()["message"]

    # 软删引用对象后可删（语义为软删）
    with SessionLocal() as db:
        obj = db.get(MapObject, obj_id)
        assert obj is not None
        obj.deleted_at = obj.updated_at
        db.commit()
    assert (
        client.delete(f"/api/v1/object-types/{type_id}", headers=headers).status_code == 204
    )
    assert client.delete(f"/api/v1/object-types/{type_id}", headers=headers).status_code == 404
    assert client.get(f"/api/v1/projects/{pid}/object-types", headers=headers).json() == []

    # 删除后可用同一 code 重建（复用软删记录，字段全新）
    recreated = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": "poi",
            "name": "地点2",
            "geometry_kind": "point",
            "attributes": [{"key": "title", "label": "标题", "field_type": "text"}],
        },
    )
    assert recreated.status_code == 201, recreated.text
    assert recreated.json()["id"] == type_id
    assert [a["key"] for a in recreated.json()["attributes"]] == ["title"]

    # 系统类型不可删
    sys_type = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "sys_like", "name": "系统类型", "geometry_kind": "point"},
    ).json()
    with SessionLocal() as db:
        row = db.get(ObjectType, uuid.UUID(sys_type["id"]))
        assert row is not None
        row.is_system = True
        db.commit()
    resp = client.delete(f"/api/v1/object-types/{sys_type['id']}", headers=headers)
    assert resp.status_code == 422
    assert "系统" in resp.json()["message"]

    # 平台预置类型：平台端点可见；不可被用户改/删；不混入项目列表
    with SessionLocal() as db:
        platform_type = ObjectType(
            project_id=None,
            code="tst_platform_poi",
            name="平台地点",
            geometry_kind="point",
            is_system=True,
        )
        db.add(platform_type)
        db.flush()
        db.add(
            AttributeDefinition(
                object_type_id=platform_type.id,
                key="name",
                label="名称",
                field_type="text",
            )
        )
        db.commit()
        platform_id = str(platform_type.id)

    platform_list = client.get("/api/v1/object-types/platform", headers=headers)
    assert platform_list.status_code == 200
    assert any(item["code"] == "tst_platform_poi" for item in platform_list.json())
    assert client.get("/api/v1/object-types/platform").status_code == 401
    project_list = client.get(f"/api/v1/projects/{pid}/object-types", headers=headers).json()
    assert all(item["project_id"] == pid for item in project_list)

    resp = client.patch(
        f"/api/v1/object-types/{platform_id}", headers=headers, json={"name": "改名"}
    )
    assert resp.status_code == 403
    assert resp.json()["code"] == "FORBIDDEN"
    resp = client.delete(f"/api/v1/object-types/{platform_id}", headers=headers)
    assert resp.status_code == 403

    # 团队 editor 可改类型但不能删（manage）
    team_id = client.post(
        "/api/v1/workspaces", headers=headers, json={"name": "类型团队"}
    ).json()["id"]
    editor = accounts.register(prefix="oe")
    client.post(
        f"/api/v1/workspaces/{team_id}/members",
        headers=headers,
        json={"username_or_email": editor["email"], "role": "editor"},
    )
    team_project = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": team_id, "name": "团队类型项目"},
    ).json()
    team_type = client.post(
        f"/api/v1/projects/{team_project['id']}/object-types",
        headers=headers,
        json={"code": "shop", "name": "商铺", "geometry_kind": "polygon"},
    ).json()
    editor_headers = accounts.auth_headers(editor)
    resp = client.patch(
        f"/api/v1/object-types/{team_type['id']}",
        headers=editor_headers,
        json={"name": "商铺-改"},
    )
    assert resp.status_code == 200
    resp = client.delete(f"/api/v1/object-types/{team_type['id']}", headers=editor_headers)
    assert resp.status_code == 403


def test_template_list_create_delete_and_apply_roundtrip(accounts):
    owner, ws_id, pid = _setup_project(accounts, "tp")
    client = accounts.client
    owner_headers = accounts.auth_headers(owner)

    # 源项目内容：对象类型 + 图层
    client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=owner_headers,
        json={
            "code": "farm_plot",
            "name": "农田",
            "geometry_kind": "polygon",
            "attributes": [{"key": "crop", "label": "作物", "field_type": "text"}],
        },
    )
    client.post(
        f"/api/v1/projects/{pid}/layers",
        headers=owner_headers,
        json={"name": "底图", "style": {"color": "#fff"}},
    )
    client.post(
        f"/api/v1/projects/{pid}/layers",
        headers=owner_headers,
        json={"name": "标注", "default_visible": False},
    )

    assert client.get("/api/v1/templates", headers=owner_headers).json() == []

    resp = client.post(
        "/api/v1/templates",
        headers=owner_headers,
        json={"name": "农田模板", "workspace_id": ws_id, "source_project_id": pid},
    )
    assert resp.status_code == 201, resp.text
    template = resp.json()
    assert template["name"] == "农田模板"
    assert template["workspace_id"] == ws_id
    assert template["source_project_id"] == pid
    assert template["created_at"]
    template_id = template["id"]

    # payload 提取正确
    with SessionLocal() as db:
        row = db.get(MapTemplate, uuid.UUID(template_id))
        assert row is not None
        payload = row.payload
        assert [t["code"] for t in payload["object_types"]] == ["farm_plot"]
        assert [a["key"] for a in payload["object_types"][0]["attributes"]] == ["crop"]
        assert [layer["name"] for layer in payload["layers"]] == ["底图", "标注"]
        assert payload["layers"][0]["style"] == {"color": "#fff"}
        assert payload["layers"][1]["default_visible"] is False

    # 列表/过滤
    listed = client.get("/api/v1/templates", headers=owner_headers).json()
    assert [t["id"] for t in listed] == [template_id]
    filtered = client.get(
        f"/api/v1/templates?workspace_id={ws_id}", headers=owner_headers
    ).json()
    assert [t["id"] for t in filtered] == [template_id]
    assert (
        client.get(
            f"/api/v1/templates?workspace_id={uuid.uuid4()}", headers=owner_headers
        ).status_code
        == 404
    )

    # 平台模板（created_by=owner）对所有人可见，且非属主不可删
    with SessionLocal() as db:
        platform = MapTemplate(
            workspace_id=None,
            name="平台模板",
            payload={"object_types": [], "layers": []},
            created_by=uuid.UUID(owner["id"]),
        )
        db.add(platform)
        db.commit()
        platform_id = str(platform.id)

    other = accounts.register(prefix="tq")
    other_headers = accounts.auth_headers(other)
    other_ws = next(
        i["id"]
        for i in client.get("/api/v1/workspaces", headers=other_headers).json()["items"]
        if i["type"] == "personal"
    )
    other_ids = {t["id"] for t in client.get("/api/v1/templates", headers=other_headers).json()}
    assert other_ids == {platform_id}  # 看不到 owner 的个人模板
    assert (
        client.get(
            f"/api/v1/templates?workspace_id={ws_id}", headers=other_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/templates",
            headers=other_headers,
            json={"name": "越权模板", "workspace_id": other_ws, "source_project_id": pid},
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/templates/{template_id}", headers=other_headers).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/templates/{platform_id}", headers=other_headers).status_code
        == 403
    )

    # 应用模板创建新项目 → 类型/字段/图层完整复制
    resp = client.post(
        "/api/v1/projects",
        headers=owner_headers,
        json={"workspace_id": ws_id, "name": "模板项目", "template_id": template_id},
    )
    assert resp.status_code == 201, resp.text
    new_pid = resp.json()["id"]
    new_types = client.get(
        f"/api/v1/projects/{new_pid}/object-types", headers=owner_headers
    ).json()
    assert [t["code"] for t in new_types] == ["farm_plot"]
    assert [a["key"] for a in new_types[0]["attributes"]] == ["crop"]
    new_layers = client.get(f"/api/v1/projects/{new_pid}/layers", headers=owner_headers).json()
    assert [(layer["name"], layer["order_index"]) for layer in new_layers] == [
        ("底图", 0),
        ("标注", 1),
    ]
    assert new_layers[0]["style"] == {"color": "#fff"}

    # workspace owner 可删成员保存的模板；成员（非属主）不可删他人的
    team_id = client.post(
        "/api/v1/workspaces", headers=owner_headers, json={"name": "模板团队"}
    ).json()["id"]
    member = accounts.register(prefix="tm")
    client.post(
        f"/api/v1/workspaces/{team_id}/members",
        headers=owner_headers,
        json={"username_or_email": member["email"], "role": "editor"},
    )
    member_headers = accounts.auth_headers(member)
    member_project = client.post(
        "/api/v1/projects",
        headers=member_headers,
        json={"workspace_id": team_id, "name": "成员项目"},
    ).json()
    member_template = client.post(
        "/api/v1/templates",
        headers=member_headers,
        json={
            "name": "成员模板",
            "workspace_id": team_id,
            "source_project_id": member_project["id"],
        },
    )
    assert member_template.status_code == 201, member_template.text
    member_template_id = member_template.json()["id"]
    # workspace owner 删除成员创建的团队模板 → 204
    assert (
        client.delete(f"/api/v1/templates/{member_template_id}", headers=owner_headers).status_code
        == 204
    )

    # 属主删除自己的模板
    assert (
        client.delete(f"/api/v1/templates/{template_id}", headers=owner_headers).status_code
        == 204
    )
    assert client.delete(f"/api/v1/templates/{template_id}", headers=owner_headers).status_code == 404
    remaining_ids = {
        t["id"] for t in client.get("/api/v1/templates", headers=owner_headers).json()
    }
    assert template_id not in remaining_ids
    # 平台模板属主删除
    assert (
        client.delete(f"/api/v1/templates/{platform_id}", headers=owner_headers).status_code
        == 204
    )
