"""区域（5.x）与图层（6.x）集成测试：真实 PostgreSQL + Redis。"""

from __future__ import annotations

import uuid

from geoalchemy2.elements import WKTElement

from app.core.database import SessionLocal
from app.models.map import MapObject, ObjectType

VALID_MULTI = {
    "type": "MultiPolygon",
    "coordinates": [
        [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.1], [120.0, 30.0]]]
    ],
}
VALID_POLY = {
    "type": "Polygon",
    "coordinates": [[[120.2, 30.2], [120.3, 30.2], [120.3, 30.3], [120.2, 30.2]]],
}
VALID_POLY_2 = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.4, 30.0], [120.4, 30.4], [120.0, 30.0]]],
}
BOWTIE = {
    "type": "Polygon",
    "coordinates": [[[0.0, 0.0], [1.0, 1.0], [1.0, 0.0], [0.0, 1.0], [0.0, 0.0]]],
}
UNCLOSED = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.1]]],
}
SWAPPED_LAT_LNG = {
    "type": "Polygon",
    "coordinates": [[[30.0, 120.0], [30.1, 120.0], [30.1, 120.1], [30.0, 120.1], [30.0, 120.0]]],
}


def _setup_project(accounts, prefix: str = "r") -> tuple[dict, uuid.UUID]:
    account = accounts.register(prefix=prefix)
    client = accounts.client
    headers = accounts.auth_headers(account)
    ws_resp = client.get("/api/v1/workspaces", headers=headers)
    ws_id = next(i["id"] for i in ws_resp.json()["items"] if i["type"] == "personal")
    proj_resp = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws_id, "name": f"{prefix}项目"},
    )
    assert proj_resp.status_code == 201, proj_resp.text
    return account, uuid.UUID(proj_resp.json()["id"])


def _seed_object(project_id: uuid.UUID, owner_id: uuid.UUID, *, region_id=None, layer_id=None) -> uuid.UUID:
    with SessionLocal() as db:
        object_type = ObjectType(
            project_id=project_id,
            code=f"t_{uuid.uuid4().hex[:8]}",
            name="测试类型",
            geometry_kind="point",
            is_system=True,
        )
        db.add(object_type)
        db.flush()
        obj = MapObject(
            project_id=project_id,
            object_type_id=object_type.id,
            region_id=region_id,
            layer_id=layer_id,
            name="引用对象",
            geom=WKTElement("POINT(120.05 30.05)", srid=4326),
            owner_id=owner_id,
            status="draft",
            visibility="private",
        )
        db.add(obj)
        db.commit()
        return obj.id


def _delete_object(obj_id: uuid.UUID) -> None:
    with SessionLocal() as db:
        obj = db.get(MapObject, obj_id)
        assert obj is not None
        obj.deleted_at = obj.updated_at
        db.commit()


def test_region_crud_geometry_validation_and_versioning(accounts):
    account, pid = _setup_project(accounts, "rg")
    client = accounts.client
    headers = accounts.auth_headers(account)

    # 创建 MultiPolygon
    resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "园区", "geometry": VALID_MULTI},
    )
    assert resp.status_code == 201, resp.text
    region = resp.json()
    assert region["project_id"] == str(pid)
    assert region["parent_id"] is None
    assert region["geometry"]["type"] == "MultiPolygon"
    assert region["version"] == 1
    rid = region["id"]

    # 创建子区域：Polygon 自动归一为 MultiPolygon
    resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "子区域", "parent_id": rid, "geometry": VALID_POLY},
    )
    assert resp.status_code == 201, resp.text
    child = resp.json()
    assert child["parent_id"] == rid
    assert child["geometry"]["type"] == "MultiPolygon"

    # 几何/坐标校验
    bowtie = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "蝴蝶结", "geometry": BOWTIE},
    )
    assert bowtie.status_code == 422
    assert bowtie.json()["code"] == "GEOMETRY_INVALID"
    details = bowtie.json()["details"]
    assert details["reason"]
    assert details["coordinate"] == [0.5, 0.5]

    resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "未闭合", "geometry": UNCLOSED},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "GEOMETRY_INVALID"

    resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "经纬度颠倒", "geometry": SWAPPED_LAT_LNG},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "SRID_MISMATCH"

    resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "点", "geometry": {"type": "Point", "coordinates": [120, 30]}},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "GEOMETRY_INVALID"

    resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "孤儿", "parent_id": str(uuid.uuid4()), "geometry": VALID_MULTI},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "NOT_FOUND"

    # 平铺列表（含 version，供 PATCH 乐观锁使用）
    listed = client.get(f"/api/v1/projects/{pid}/regions", headers=headers)
    assert listed.status_code == 200
    items = listed.json()
    assert isinstance(items, list) and len(items) == 2
    assert {item["id"] for item in items} == {rid, child["id"]}
    assert all("version" in item for item in items)

    # 乐观锁更新：正确版本 → 200，version+1
    resp = client.patch(
        f"/api/v1/regions/{rid}",
        headers=headers,
        json={"name": "园区改名", "expected_version": 1},
    )
    assert resp.status_code == 200
    assert resp.json()["name"] == "园区改名"
    assert resp.json()["version"] == 2

    # 过期版本 → 409 OBJECT_VERSION_CONFLICT
    stale = client.patch(
        f"/api/v1/regions/{rid}",
        headers=headers,
        json={"name": "过期写入", "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "OBJECT_VERSION_CONFLICT"
    assert stale.json()["details"]["latest_version"] == 2

    # 更新几何
    resp = client.patch(
        f"/api/v1/regions/{rid}",
        headers=headers,
        json={"geometry": VALID_POLY_2, "expected_version": 2},
    )
    assert resp.status_code == 200
    assert resp.json()["version"] == 3
    lng_lat = resp.json()["geometry"]["coordinates"][0][0]
    assert lng_lat[0] == [120.0, 30.0]
    assert lng_lat[2] == [120.4, 30.4]

    # 非法几何不消耗版本
    bad = client.patch(
        f"/api/v1/regions/{rid}",
        headers=headers,
        json={"geometry": BOWTIE, "expected_version": 3},
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "GEOMETRY_INVALID"
    listed = client.get(f"/api/v1/projects/{pid}/regions", headers=headers).json()
    assert next(i for i in listed if i["id"] == rid)["version"] == 3

    # 缺 expected_version → 422
    resp = client.patch(f"/api/v1/regions/{rid}", headers=headers, json={"name": "x"})
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"

    # 无变更字段且版本匹配 → 幂等返回
    resp = client.patch(
        f"/api/v1/regions/{rid}", headers=headers, json={"expected_version": 3}
    )
    assert resp.status_code == 200
    assert resp.json()["version"] == 3

    # 他人无权限
    other = accounts.register(prefix="ro")
    other_headers = accounts.auth_headers(other)
    assert (
        client.get(f"/api/v1/projects/{pid}/regions", headers=other_headers).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/regions",
            headers=other_headers,
            json={"name": "越权", "geometry": VALID_MULTI},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/regions/{rid}",
            headers=other_headers,
            json={"name": "越权", "expected_version": 3},
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/regions/{rid}", headers=other_headers).status_code == 403
    )

    # 不存在的项目
    resp = client.get(f"/api/v1/projects/{uuid.uuid4()}/regions", headers=headers)
    assert resp.status_code == 404
    # 未认证
    assert client.get(f"/api/v1/projects/{pid}/regions").status_code == 401

    # 清理引用对象后删除子区域与父区域
    assert client.delete(f"/api/v1/regions/{child['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/regions/{rid}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/projects/{pid}/regions", headers=headers).json() == []
    assert client.delete(f"/api/v1/regions/{rid}", headers=headers).status_code == 404


def test_region_delete_guards(accounts):
    account, pid = _setup_project(accounts, "rd")
    client = accounts.client
    headers = accounts.auth_headers(account)
    owner_id = uuid.UUID(account["id"])

    parent = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "父", "geometry": VALID_MULTI},
    ).json()
    child = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "子", "parent_id": parent["id"], "geometry": VALID_POLY},
    ).json()

    # 有子区域不可删
    resp = client.delete(f"/api/v1/regions/{parent['id']}", headers=headers)
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"
    assert "子区域" in resp.json()["message"]

    # 有对象引用不可删
    obj_id = _seed_object(pid, owner_id, region_id=uuid.UUID(child["id"]))
    resp = client.delete(f"/api/v1/regions/{child['id']}", headers=headers)
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"
    assert "对象" in resp.json()["message"]

    _delete_object(obj_id)
    assert client.delete(f"/api/v1/regions/{child['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/regions/{parent['id']}", headers=headers).status_code == 204


def test_layer_crud_ordering_versioning_and_permissions(accounts):
    account, pid = _setup_project(accounts, "ly")
    client = accounts.client
    headers = accounts.auth_headers(account)
    owner_id = uuid.UUID(account["id"])

    resp = client.post(
        f"/api/v1/projects/{pid}/layers",
        headers=headers,
        json={"name": "底图", "style": {"color": "#fff"}},
    )
    assert resp.status_code == 201, resp.text
    layer_a = resp.json()
    assert layer_a["order_index"] == 0
    assert layer_a["default_visible"] is True
    assert layer_a["version"] == 1
    assert layer_a["style"] == {"color": "#fff"}

    resp = client.post(
        f"/api/v1/projects/{pid}/layers",
        headers=headers,
        json={"name": "标注", "default_visible": False},
    )
    assert resp.status_code == 201
    layer_b = resp.json()
    assert layer_b["order_index"] == 1
    assert layer_b["default_visible"] is False

    listed = client.get(f"/api/v1/projects/{pid}/layers", headers=headers)
    assert listed.status_code == 200
    assert [item["name"] for item in listed.json()] == ["底图", "标注"]

    # 乐观锁更新
    resp = client.patch(
        f"/api/v1/layers/{layer_b['id']}",
        headers=headers,
        json={
            "name": "标注2",
            "default_visible": True,
            "style": {"font": 12},
            "expected_version": 1,
        },
    )
    assert resp.status_code == 200
    updated = resp.json()
    assert updated["name"] == "标注2"
    assert updated["default_visible"] is True
    assert updated["style"] == {"font": 12}
    assert updated["version"] == 2

    stale = client.patch(
        f"/api/v1/layers/{layer_b['id']}",
        headers=headers,
        json={"name": "过期", "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "OBJECT_VERSION_CONFLICT"
    assert stale.json()["details"]["latest_version"] == 2

    assert (
        client.patch(
            f"/api/v1/layers/{layer_b['id']}",
            headers=headers,
            json={"name": "缺版本"},
        ).status_code
        == 422
    )

    # 重排严格乐观锁：缺版本 422 / 过期版本 409
    assert (
        client.put(
            f"/api/v1/layers/{layer_b['id']}/order", headers=headers, json={"order_index": 0}
        ).status_code
        == 422
    )
    stale_order = client.put(
        f"/api/v1/layers/{layer_b['id']}/order",
        headers=headers,
        json={"order_index": 0, "expected_version": 1},
    )
    assert stale_order.status_code == 409
    assert stale_order.json()["code"] == "OBJECT_VERSION_CONFLICT"
    assert stale_order.json()["details"]["latest_version"] == 2

    # 整体重排：B 移到 0；B（1→0）与 A（0→1）的 version 均 +1
    resp = client.put(
        f"/api/v1/layers/{layer_b['id']}/order",
        headers=headers,
        json={"order_index": 0, "expected_version": 2},
    )
    assert resp.status_code == 200, resp.text
    ordered = resp.json()
    assert [item["name"] for item in ordered] == ["标注2", "底图"]
    assert [item["order_index"] for item in ordered] == [0, 1]
    by_id = {item["id"]: item for item in ordered}
    assert by_id[layer_b["id"]]["version"] == 3
    assert by_id[layer_a["id"]]["version"] == 2

    listed = client.get(f"/api/v1/projects/{pid}/layers", headers=headers).json()
    assert [item["name"] for item in listed] == ["标注2", "底图"]

    # 顺序变化已推进 version：对 A 用旧版本 PATCH 也会冲突
    conflict_a = client.patch(
        f"/api/v1/layers/{layer_a['id']}",
        headers=headers,
        json={"name": "底图2", "expected_version": 1},
    )
    assert conflict_a.status_code == 409
    assert conflict_a.json()["details"]["latest_version"] == 2

    # 目标位置未变化 → 幂等空操作，不递增任何版本
    noop = client.put(
        f"/api/v1/layers/{layer_b['id']}/order",
        headers=headers,
        json={"order_index": 0, "expected_version": 3},
    )
    assert noop.status_code == 200
    noop_versions = {item["id"]: item["version"] for item in noop.json()}
    assert noop_versions == {layer_b["id"]: 3, layer_a["id"]: 2}

    # 再次重排：B 移回末尾（0→1：B v4，A v3）
    resp = client.put(
        f"/api/v1/layers/{layer_b['id']}/order",
        headers=headers,
        json={"order_index": 1, "expected_version": 3},
    )
    assert resp.status_code == 200
    reordered = resp.json()
    assert [item["name"] for item in reordered] == ["底图", "标注2"]
    reordered_versions = {item["id"]: item["version"] for item in reordered}
    assert reordered_versions == {layer_b["id"]: 4, layer_a["id"]: 3}

    # 越界 / 负值
    resp = client.put(
        f"/api/v1/layers/{layer_b['id']}/order",
        headers=headers,
        json={"order_index": 5, "expected_version": 4},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"
    resp = client.put(
        f"/api/v1/layers/{layer_b['id']}/order",
        headers=headers,
        json={"order_index": -1, "expected_version": 4},
    )
    assert resp.status_code == 422

    # 含对象的图层不可删
    obj_id = _seed_object(pid, owner_id, layer_id=uuid.UUID(layer_a["id"]))
    resp = client.delete(f"/api/v1/layers/{layer_a['id']}", headers=headers)
    assert resp.status_code == 422
    assert resp.json()["code"] == "VALIDATION_ERROR"
    assert "对象" in resp.json()["message"]
    _delete_object(obj_id)
    assert client.delete(f"/api/v1/layers/{layer_a['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/layers/{layer_a['id']}", headers=headers).status_code == 404
    assert len(client.get(f"/api/v1/projects/{pid}/layers", headers=headers).json()) == 1

    # 权限：他人全拒
    other = accounts.register(prefix="lz")
    other_headers = accounts.auth_headers(other)
    assert (
        client.get(f"/api/v1/projects/{pid}/layers", headers=other_headers).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/layers",
            headers=other_headers,
            json={"name": "越权层"},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/layers/{layer_b['id']}",
            headers=other_headers,
            json={"name": "越权", "expected_version": 4},
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"/api/v1/layers/{layer_b['id']}/order",
            headers=other_headers,
            json={"order_index": 0, "expected_version": 4},
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/layers/{layer_b['id']}", headers=other_headers).status_code
        == 403
    )
