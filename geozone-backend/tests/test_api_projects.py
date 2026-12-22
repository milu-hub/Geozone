"""项目模块集成测试（接口 4.1~4.8）：真实 PostgreSQL + Redis。"""

from __future__ import annotations

import uuid

from geoalchemy2.elements import WKTElement
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.governance import EditLog, MapVersion, ObjectVersion
from app.models.map import AttributeDefinition, MapLayer, MapObject, MapTemplate, ObjectType
from app.services.object_snapshot import build_snapshot


def _personal_workspace_id(accounts, account) -> str:
    resp = accounts.client.get("/api/v1/workspaces", headers=accounts.auth_headers(account))
    assert resp.status_code == 200, resp.text
    return next(item["id"] for item in resp.json()["items"] if item["type"] == "personal")


def _create_team(accounts, account, name: str = "团队") -> str:
    resp = accounts.client.post(
        "/api/v1/workspaces", headers=accounts.auth_headers(account), json={"name": name}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _create_project(accounts, account, workspace_id: str, name: str = "项目", **extra) -> dict:
    resp = accounts.client.post(
        "/api/v1/projects",
        headers=accounts.auth_headers(account),
        json={"workspace_id": workspace_id, "name": name, **extra},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _seed_object(
    db,
    project_id: uuid.UUID,
    type_id: uuid.UUID,
    owner_id: uuid.UUID,
    name: str,
    *,
    status: str = "published",
    version: int = 1,
) -> uuid.UUID:
    obj = MapObject(
        project_id=project_id,
        object_type_id=type_id,
        name=name,
        geom=WKTElement("POINT(120.1 30.2)", srid=4326),
        owner_id=owner_id,
        status=status,
        visibility="private",
        version=version,
    )
    db.add(obj)
    db.flush()
    db.add(
        ObjectVersion(
            object_id=obj.id,
            version=obj.version,
            data=build_snapshot(obj),
            created_by=owner_id,
        )
    )
    return obj.id


def test_project_crud_and_stats(accounts):
    owner = accounts.register(prefix="pa")
    other = accounts.register(prefix="pb")
    client = accounts.client
    ws_id = _personal_workspace_id(accounts, owner)

    created = _create_project(accounts, owner, ws_id, name="我的村庄", description="初始描述")
    assert created["workspace_id"] == ws_id
    assert created["status"] == "active"
    assert created["role"] == "owner"
    assert created["object_count"] == 0
    assert created["created_by"] == owner["id"]
    pid = created["id"]

    detail = client.get(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(owner))
    assert detail.status_code == 200
    body = detail.json()
    assert body["stats"] == {"regions": 0, "objects": 0, "floors": 0}
    assert body["description"] == "初始描述"

    res = client.patch(
        f"/api/v1/projects/{pid}",
        headers=accounts.auth_headers(owner),
        json={"name": "新名字", "description": "改过了", "status": "archived"},
    )
    assert res.status_code == 200
    assert res.json()["name"] == "新名字"
    assert res.json()["description"] == "改过了"
    assert res.json()["status"] == "archived"

    # description 显式置空 → 输出空串；非法 status → 422
    res = client.patch(
        f"/api/v1/projects/{pid}",
        headers=accounts.auth_headers(owner),
        json={"description": None},
    )
    assert res.status_code == 200
    assert res.json()["description"] == ""

    res = client.patch(
        f"/api/v1/projects/{pid}",
        headers=accounts.auth_headers(owner),
        json={"status": "deleted"},
    )
    assert res.status_code == 422
    assert res.json()["code"] == "VALIDATION_ERROR"

    # 列表筛选：q / mine / workspace_id
    res = client.get("/api/v1/projects?q=新名", headers=accounts.auth_headers(owner))
    assert res.json()["total"] == 1
    res = client.get("/api/v1/projects?q=%25", headers=accounts.auth_headers(owner))
    assert res.json()["total"] == 0  # LIKE 通配符已转义
    res = client.get("/api/v1/projects?mine=true", headers=accounts.auth_headers(owner))
    assert res.json()["total"] == 1
    res = client.get(
        f"/api/v1/projects?workspace_id={ws_id}", headers=accounts.auth_headers(owner)
    )
    assert res.json()["total"] == 1

    # 越权：他人不可见/不可访问/不可在他人空间建项目
    res = client.get("/api/v1/projects", headers=accounts.auth_headers(other))
    assert res.json()["total"] == 0
    res = client.get(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(other))
    assert res.status_code == 403
    assert res.json()["code"] == "FORBIDDEN"
    res = client.get(
        f"/api/v1/projects?workspace_id={ws_id}", headers=accounts.auth_headers(other)
    )
    assert res.status_code == 403
    res = client.post(
        "/api/v1/projects",
        headers=accounts.auth_headers(other),
        json={"workspace_id": ws_id, "name": "越权项目"},
    )
    assert res.status_code == 403

    # 不存在的空间/项目
    res = client.get(
        f"/api/v1/projects?workspace_id={uuid.uuid4()}", headers=accounts.auth_headers(owner)
    )
    assert res.status_code == 404
    res = client.post(
        "/api/v1/projects",
        headers=accounts.auth_headers(owner),
        json={"workspace_id": str(uuid.uuid4()), "name": "空"},
    )
    assert res.status_code == 404
    res = client.get(f"/api/v1/projects/{uuid.uuid4()}", headers=accounts.auth_headers(owner))
    assert res.status_code == 404

    # 软删除后不可见
    res = client.delete(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(owner))
    assert res.status_code == 204
    res = client.get(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(owner))
    assert res.status_code == 404
    res = client.get("/api/v1/projects", headers=accounts.auth_headers(owner))
    assert res.json()["total"] == 0
    res = client.delete(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(owner))
    assert res.status_code == 404


def test_project_permissions_with_team_roles(accounts):
    owner = accounts.register(prefix="po")
    editor = accounts.register(prefix="pe")
    viewer = accounts.register(prefix="pv")
    outsider = accounts.register(prefix="px")
    client = accounts.client

    team_id = _create_team(accounts, owner)
    for target, role in ((editor, "editor"), (viewer, "viewer")):
        resp = client.post(
            f"/api/v1/workspaces/{team_id}/members",
            headers=accounts.auth_headers(owner),
            json={"username_or_email": target["email"], "role": role},
        )
        assert resp.status_code == 201, resp.text

    project = _create_project(accounts, owner, team_id, name="团队项目")
    pid = project["id"]

    # viewer：可读不可写、不可建项目
    res = client.get(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(viewer))
    assert res.status_code == 200
    assert res.json()["role"] == "viewer"
    res = client.patch(
        f"/api/v1/projects/{pid}",
        headers=accounts.auth_headers(viewer),
        json={"name": "越权"},
    )
    assert res.status_code == 403
    res = client.post(
        "/api/v1/projects",
        headers=accounts.auth_headers(viewer),
        json={"workspace_id": team_id, "name": "viewer 项目"},
    )
    assert res.status_code == 403

    # editor：可读可建，不可管理他人项目
    res = client.get(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(editor))
    assert res.json()["role"] == "editor"
    res = client.patch(
        f"/api/v1/projects/{pid}",
        headers=accounts.auth_headers(editor),
        json={"name": "editor 改名"},
    )
    assert res.status_code == 403

    own = _create_project(accounts, editor, team_id, name="editor 自建")
    assert own["role"] == "owner"
    res = client.patch(
        f"/api/v1/projects/{own['id']}",
        headers=accounts.auth_headers(editor),
        json={"name": "自建可管理"},
    )
    assert res.status_code == 200

    # 空间 owner 可管理成员创建的项目
    res = client.patch(
        f"/api/v1/projects/{own['id']}",
        headers=accounts.auth_headers(owner),
        json={"name": "owner 介入"},
    )
    assert res.status_code == 200
    assert res.json()["role"] == "owner"
    res = client.delete(
        f"/api/v1/projects/{own['id']}", headers=accounts.auth_headers(owner)
    )
    assert res.status_code == 204

    # 非成员
    res = client.get(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(outsider))
    assert res.status_code == 403
    res = client.get("/api/v1/projects", headers=accounts.auth_headers(outsider))
    assert res.json()["total"] == 0
    res = client.post(
        "/api/v1/projects",
        headers=accounts.auth_headers(outsider),
        json={"workspace_id": team_id, "name": "外人项目"},
    )
    assert res.status_code == 403


def test_project_creation_with_template(accounts):
    owner = accounts.register(prefix="pt")
    client = accounts.client
    ws_id = _personal_workspace_id(accounts, owner)

    payload = {
        "object_types": [
            {
                "code": "farm_plot",
                "name": "农田",
                "geometry_kind": "polygon",
                "attributes": [
                    {
                        "key": "crop",
                        "label": "作物",
                        "field_type": "text",
                        "required": False,
                        "searchable": True,
                    }
                ],
            }
        ],
        "layers": [{"name": "默认图层", "order_index": 0, "default_visible": True, "style": {}}],
    }
    with SessionLocal() as db:
        template = MapTemplate(
            workspace_id=None,
            name="平台模板",
            payload=payload,
            created_by=uuid.UUID(owner["id"]),
        )
        db.add(template)
        db.commit()
        template_id = str(template.id)

    project = _create_project(accounts, owner, ws_id, name="模板项目", template_id=template_id)
    pid = uuid.UUID(project["id"])

    with SessionLocal() as db:
        types = db.scalars(select(ObjectType).where(ObjectType.project_id == pid)).all()
        assert [t.code for t in types] == ["farm_plot"]
        assert types[0].geometry_kind == "polygon"
        attrs = db.scalars(
            select(AttributeDefinition).where(
                AttributeDefinition.object_type_id == types[0].id
            )
        ).all()
        assert [(a.key, a.field_type, a.searchable) for a in attrs] == [("crop", "text", True)]
        layers = db.scalars(select(MapLayer).where(MapLayer.project_id == pid)).all()
        assert [(layer.name, layer.order_index) for layer in layers] == [("默认图层", 0)]

    # 模板不存在
    res = client.post(
        "/api/v1/projects",
        headers=accounts.auth_headers(owner),
        json={"workspace_id": ws_id, "name": "无模板", "template_id": str(uuid.uuid4())},
    )
    assert res.status_code == 404

    # 模板内容非法 → 422 且事务回滚（项目不落库）
    with SessionLocal() as db:
        bad = MapTemplate(
            workspace_id=None,
            name="坏模板",
            payload={
                "object_types": [
                    {"code": "x", "name": "X", "geometry_kind": "invalid"}
                ],
                "layers": [],
            },
            created_by=uuid.UUID(owner["id"]),
        )
        db.add(bad)
        db.commit()
        bad_id = str(bad.id)

    res = client.post(
        "/api/v1/projects",
        headers=accounts.auth_headers(owner),
        json={"workspace_id": ws_id, "name": "坏模板项目", "template_id": bad_id},
    )
    assert res.status_code == 422
    assert res.json()["code"] == "VALIDATION_ERROR"
    res = client.get("/api/v1/projects", headers=accounts.auth_headers(owner))
    assert res.json()["total"] == 1


def test_project_versions_and_restore(accounts):
    owner = accounts.register(prefix="pr")
    other = accounts.register(prefix="pz")
    client = accounts.client
    ws_id = _personal_workspace_id(accounts, owner)
    project = _create_project(accounts, owner, ws_id, name="版本项目")
    pid = uuid.UUID(project["id"])
    owner_id = uuid.UUID(owner["id"])

    with SessionLocal() as db:
        object_type = ObjectType(
            project_id=pid,
            code="poi",
            name="地点",
            geometry_kind="point",
            is_system=True,
        )
        db.add(object_type)
        db.flush()
        published_id = _seed_object(db, pid, object_type.id, owner_id, "旧名", status="published")
        draft_id = _seed_object(db, pid, object_type.id, owner_id, "草稿", status="draft")
        db.commit()

    detail = client.get(f"/api/v1/projects/{pid}", headers=accounts.auth_headers(owner))
    assert detail.json()["stats"]["objects"] == 2

    res = client.post(
        f"/api/v1/projects/{pid}/versions",
        headers=accounts.auth_headers(owner),
        json={"description": "v1 发布"},
    )
    assert res.status_code == 201, res.text
    v1 = res.json()
    assert v1["version_no"] == 1
    assert v1["source"] == "publish"
    assert v1["description"] == "v1 发布"

    res = client.post(
        f"/api/v1/projects/{pid}/versions",
        headers=accounts.auth_headers(owner),
        json={"description": "v2 发布"},
    )
    assert res.json()["version_no"] == 2

    res = client.get(
        f"/api/v1/projects/{pid}/versions", headers=accounts.auth_headers(owner)
    )
    assert res.status_code == 200
    page = res.json()
    assert page["total"] == 2
    assert [item["version_no"] for item in page["items"]] == [2, 1]

    # manifest 只包含 published 对象（草稿不入快照）
    with SessionLocal() as db:
        version = db.scalar(
            select(MapVersion).where(
                MapVersion.project_id == pid, MapVersion.version_no == 1
            )
        )
        assert version is not None
        assert version.manifest == {"objects": {str(published_id): 1}}
        assert str(draft_id) not in version.manifest["objects"]

    # 改对象到 version 2
    with SessionLocal() as db:
        obj = db.get(MapObject, published_id)
        assert obj is not None
        obj.name = "新名"
        obj.version = 2
        obj.status = "published"
        db.add(
            ObjectVersion(
                object_id=obj.id, version=2, data=build_snapshot(obj), created_by=owner_id
            )
        )
        db.commit()

    # 他人无权回滚
    res = client.post(
        f"/api/v1/projects/{pid}/versions/1/restore", headers=accounts.auth_headers(other)
    )
    assert res.status_code == 403

    # 回滚到 v1
    res = client.post(
        f"/api/v1/projects/{pid}/versions/1/restore", headers=accounts.auth_headers(owner)
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"restored_objects": 1, "conflicts": []}

    with SessionLocal() as db:
        obj = db.get(MapObject, published_id)
        assert obj is not None
        assert obj.name == "旧名"
        assert obj.version == 3  # 当前版本 +1，而非回退版本号
        restored_snapshot = db.get(ObjectVersion, (published_id, 3))
        assert restored_snapshot is not None
        assert restored_snapshot.data["name"] == "旧名"
        logs = db.scalars(
            select(EditLog).where(
                EditLog.object_id == published_id, EditLog.action == "rollback"
            )
        ).all()
        assert len(logs) == 1
        assert (logs[0].old_version, logs[0].new_version) == (2, 3)
        assert logs[0].summary["target_version"] == 1
        # 草稿对象不受影响
        draft = db.get(MapObject, draft_id)
        assert draft is not None and draft.version == 1 and draft.name == "草稿"

    # 对象软删后再回滚 → 进入 conflicts
    with SessionLocal() as db:
        obj = db.get(MapObject, published_id)
        assert obj is not None
        obj.deleted_at = obj.updated_at  # 任意非空时间
        db.commit()
    res = client.post(
        f"/api/v1/projects/{pid}/versions/1/restore", headers=accounts.auth_headers(owner)
    )
    assert res.status_code == 200
    body = res.json()
    assert body["restored_objects"] == 0
    assert len(body["conflicts"]) == 1
    assert body["conflicts"][0]["object_id"] == str(published_id)
    assert body["conflicts"][0]["reason"] == "object_not_found"

    # 不存在的版本
    res = client.post(
        f"/api/v1/projects/{pid}/versions/99/restore", headers=accounts.auth_headers(owner)
    )
    assert res.status_code == 404
    # 不存在的版本列表项目
    res = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/versions", headers=accounts.auth_headers(owner)
    )
    assert res.status_code == 404
