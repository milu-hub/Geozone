"""室内模块（9.x / 10.x）集成测试：真实 PostgreSQL + Redis。"""

from __future__ import annotations

import uuid

import pytest
from geoalchemy2.shape import to_shape

from app.core.database import SessionLocal
from app.models.indoor import Connector
from app.models.map import MapObject

# 控制点：local (0,0) → (121.4, 31.2)；100 米 = 0.1 度，作为 1:1000 的测试锚定
ANCHOR_POINTS_A = [
    {"local": {"x": 0, "y": 0}, "global": {"lat": 31.2, "lng": 121.4}},
    {"local": {"x": 100, "y": 0}, "global": {"lat": 31.2, "lng": 121.5}},
    {"local": {"x": 0, "y": 100}, "global": {"lat": 31.3, "lng": 121.4}},
]
ANCHOR_POINTS_B = [
    {"local": {"x": 0, "y": 0}, "global": {"lat": 31.3, "lng": 121.5}},
    {"local": {"x": 100, "y": 0}, "global": {"lat": 31.3, "lng": 121.6}},
    {"local": {"x": 0, "y": 100}, "global": {"lat": 31.4, "lng": 121.5}},
]
ANCHOR_AFFINE_A = {"a": 0.001, "b": 0.0, "c": 121.4, "d": 0.0, "e": 0.001, "f": 31.2}
IDENTITY = {"a": 1.0, "b": 0.0, "c": 0.0, "d": 0.0, "e": 1.0, "f": 0.0}


def _rect(x0: float, y0: float, x1: float, y1: float) -> dict:
    return {
        "type": "Polygon",
        "coordinates": [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]],
    }


ROOM_A = _rect(0, 0, 10, 8)  # 80 m²
ROOM_B = _rect(10, 0, 20, 8)  # 80 m²
ROOM_C = _rect(0, 10, 6, 16)  # 36 m²
BUILDING_POLY = _rect(121.39, 31.19, 121.42, 31.22)


def _setup_project(accounts, prefix: str = "in"):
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
    return account, headers, proj_resp.json()["id"]


def _create_building(client, headers, pid, **extra) -> dict:
    resp = client.post(
        f"/api/v1/projects/{pid}/buildings",
        headers=headers,
        json={"name": "园区 1 号楼", **extra},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_floor(client, headers, building_id, name="1F", level=1, **extra) -> dict:
    resp = client.post(
        f"/api/v1/buildings/{building_id}/floors",
        headers=headers,
        json={"name": name, "level_index": level, **extra},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _platform_type_id(client, headers, code: str) -> str:
    resp = client.get("/api/v1/object-types/platform", headers=headers)
    assert resp.status_code == 200, resp.text
    return next(item["id"] for item in resp.json() if item["code"] == code)


def test_building_and_floors_crud(accounts):
    owner, headers, pid = _setup_project(accounts, "bd")
    client = accounts.client

    # 9.1 带几何创建
    building = _create_building(
        client,
        headers,
        pid,
        building_type="office",
        address="测试路 1 号",
        description="教学楼",
        geometry=BUILDING_POLY,
        visibility="shared",
    )
    assert building["building_id"] == building["id"]
    assert building["professional"]["building"]["building_type"] == "office"
    assert building["professional"]["building"]["address"] == "测试路 1 号"
    assert building["floors"] == []
    assert building["geometry"]["type"] == "Polygon"

    # 9.1 不带几何（POINT EMPTY 占位）与坏几何
    b2 = _create_building(client, headers, pid, name="无轮廓楼")
    assert b2["geometry"] is None
    bad = client.post(
        f"/api/v1/projects/{pid}/buildings",
        headers=headers,
        json={"name": "坏楼", "geometry": "not-geojson"},
    )
    assert bad.status_code == 422

    bid = building["id"]
    # 9.2 详情
    detail = client.get(f"/api/v1/buildings/{bid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["floors"] == []

    # 9.3 楼层创建：默认恒等锚定 + 平面尺寸/高度
    f_b1 = _create_floor(
        client,
        headers,
        bid,
        name="B1",
        level=-1,
        plane_size={"width_m": 80, "height_m": 60},
        height_m=4.5,
    )
    assert f_b1["anchor"] == IDENTITY
    assert f_b1["plane_size"] == {"width_m": 80.0, "height_m": 60.0}
    assert f_b1["height_m"] == 4.5
    assert f_b1["version"] == 1
    assert f_b1["building_id"] == bid

    f_1f = _create_floor(client, headers, bid, name="1F", level=1, anchor=ANCHOR_POINTS_A)
    assert f_1f["anchor"]["a"] == pytest.approx(ANCHOR_AFFINE_A["a"])
    assert f_1f["anchor"]["c"] == pytest.approx(ANCHOR_AFFINE_A["c"])
    assert f_1f["anchor"]["e"] == pytest.approx(ANCHOR_AFFINE_A["e"])
    assert f_1f["anchor"]["f"] == pytest.approx(ANCHOR_AFFINE_A["f"])

    # 重复 level_index / 非法锚定
    dup = client.post(
        f"/api/v1/buildings/{bid}/floors",
        headers=headers,
        json={"name": "1F again", "level_index": 1},
    )
    assert dup.status_code == 409
    assert dup.json()["code"] == "LEVEL_INDEX_DUPLICATED"
    bad_anchor = client.post(
        f"/api/v1/buildings/{bid}/floors",
        headers=headers,
        json={"name": "2F", "level_index": 2, "anchor": {"a": 1}},
    )
    assert bad_anchor.status_code == 422
    assert bad_anchor.json()["code"] == "VALIDATION_ERROR"
    bad_points = client.post(
        f"/api/v1/buildings/{bid}/floors",
        headers=headers,
        json={"name": "2F", "level_index": 2, "anchor": ANCHOR_POINTS_A[:1]},
    )
    assert bad_points.status_code == 422

    # 9.4 PATCH：name 正常；旧版本冲突
    patch = client.patch(
        f"/api/v1/floors/{f_b1['id']}",
        headers=headers,
        json={"name": "负一层", "height_m": 5.0, "expected_version": 1},
    )
    assert patch.status_code == 200, patch.text
    assert patch.json()["name"] == "负一层"
    assert patch.json()["height_m"] == 5.0
    assert patch.json()["version"] == 2

    stale = client.patch(
        f"/api/v1/floors/{f_b1['id']}",
        headers=headers,
        json={"name": "旧版本", "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "OBJECT_VERSION_CONFLICT"
    assert stale.json()["details"]["latest_version"] == 2

    # level_index 改到已存在 → 409；改到新值 → 200，且旧序号可重建
    clash = client.patch(
        f"/api/v1/floors/{f_b1['id']}",
        headers=headers,
        json={"level_index": 1, "expected_version": 2},
    )
    assert clash.status_code == 409
    assert clash.json()["code"] == "LEVEL_INDEX_DUPLICATED"

    moved = client.patch(
        f"/api/v1/floors/{f_b1['id']}",
        headers=headers,
        json={"level_index": -2, "expected_version": 2},
    )
    assert moved.status_code == 200
    assert moved.json()["level_index"] == -2
    assert moved.json()["version"] == 3

    rebuilt = _create_floor(client, headers, bid, name="B1new", level=-1)
    assert rebuilt["level_index"] == -1

    # 9.2 楼层按 level_index 升序
    listed = client.get(f"/api/v1/buildings/{bid}", headers=headers).json()["floors"]
    assert [f["level_index"] for f in listed] == [-2, -1, 1]

    # base_attachment_id：不存在的附件 → 404
    missing_attach = client.patch(
        f"/api/v1/floors/{rebuilt['id']}",
        headers=headers,
        json={"base_attachment_id": str(uuid.uuid4()), "expected_version": 1},
    )
    assert missing_attach.status_code == 404

    # 9.6 删除：非空（有楼层对象？此处空）→ 删除成功，序号释放后可重建
    deleted = client.delete(f"/api/v1/floors/{rebuilt['id']}", headers=headers)
    assert deleted.status_code == 204
    assert client.delete(f"/api/v1/floors/{rebuilt['id']}", headers=headers).status_code == 404
    again = _create_floor(client, headers, bid, name="B1third", level=-1)
    assert again["level_index"] == -1

    # 8.5 建筑级联守卫：存在未删除楼层不可删（需先经 9.6 删楼层）；无楼层建筑可删
    blocked_building = client.delete(f"/api/v1/objects/{bid}", headers=headers)
    assert blocked_building.status_code == 422
    assert blocked_building.json()["code"] == "VALIDATION_ERROR"
    assert blocked_building.json()["details"]["floors"] == 3
    assert client.delete(f"/api/v1/objects/{b2['id']}", headers=headers).status_code == 204

    # 越权：其他账号不可读/不可改
    other = accounts.register(prefix="bo")
    other_headers = accounts.auth_headers(other)
    assert client.get(f"/api/v1/buildings/{bid}", headers=other_headers).status_code == 403
    assert (
        client.post(
            f"/api/v1/buildings/{bid}/floors",
            headers=other_headers,
            json={"name": "X", "level_index": 9},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/floors/{f_1f['id']}",
            headers=other_headers,
            json={"name": "越权", "expected_version": 1},
        ).status_code
        == 403
    )


def test_anchor_recompute_and_floor_delete_guards(accounts):
    _, headers, pid = _setup_project(accounts, "an")
    client = accounts.client
    bid = _create_building(client, headers, pid)["id"]
    floor = _create_floor(client, headers, bid, name="1F", level=1, anchor=ANCHOR_AFFINE_A)

    # 10.1 创建空间（自动派生 WGS84 geom，面积由本地多边形计算）
    created = client.post(
        f"/api/v1/floors/{floor['id']}/spaces",
        headers=headers,
        json={"name": "101 室", "space_type": "room", "local_geometry": ROOM_A},
    )
    assert created.status_code == 201, created.text
    space = created.json()
    assert space["floor_id"] == floor["id"]
    assert space["local_geometry"]["type"] == "Polygon"
    assert space["geometry"] is None  # 室内对象响应给 local_geometry
    assert space["professional"]["space"]["space_type"] == "room"
    assert space["professional"]["space"]["area_m2"] == 80.0
    assert space["version"] == 1

    # 锚定变更前：旧 bbox 命中；新 bbox 不命中
    def bbox_total(box: str) -> int:
        resp = client.get(
            f"/api/v1/projects/{pid}/objects",
            headers=headers,
            params={"bbox": box, "floor_id": floor["id"]},
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["total"]

    old_box = "121.39,31.19,121.42,31.22"
    new_box = "121.49,31.29,121.52,31.32"
    assert bbox_total(old_box) == 1
    assert bbox_total(new_box) == 0

    # 9.5 锚定更新（控制点）→ 202 + 后台重算派生 geom
    anchor_resp = client.put(
        f"/api/v1/floors/{floor['id']}/anchor",
        headers=headers,
        json={"control_points": ANCHOR_POINTS_B},
    )
    assert anchor_resp.status_code == 202, anchor_resp.text
    task_id = anchor_resp.json()["task_id"]
    assert task_id

    assert bbox_total(old_box) == 0
    assert bbox_total(new_box) == 1

    # 锚定写入后 floor 版本递增（PATCH 必须带新版本号）
    detail = client.get(f"/api/v1/buildings/{bid}", headers=headers).json()
    floor_now = next(f for f in detail["floors"] if f["id"] == floor["id"])
    assert floor_now["version"] == 2
    assert floor_now["anchor"]["a"] == pytest.approx(0.001)
    assert floor_now["anchor"]["c"] == pytest.approx(121.5)
    assert floor_now["anchor"]["f"] == pytest.approx(31.3)

    # 9.5 参数校验：二选一 / 控制点不足
    both = client.put(
        f"/api/v1/floors/{floor['id']}/anchor",
        headers=headers,
        json={"control_points": ANCHOR_POINTS_B, "affine": ANCHOR_AFFINE_A},
    )
    assert both.status_code == 422
    neither = client.put(f"/api/v1/floors/{floor['id']}/anchor", headers=headers, json={})
    assert neither.status_code == 422
    single = client.put(
        f"/api/v1/floors/{floor['id']}/anchor",
        headers=headers,
        json={"control_points": ANCHOR_POINTS_B[:1]},
    )
    assert single.status_code == 422

    # 9.6 非空楼层不可删
    blocked = client.delete(f"/api/v1/floors/{floor['id']}", headers=headers)
    assert blocked.status_code == 422
    assert blocked.json()["details"]["objects"] == 1

    # 删除空间（8.5）后空楼层可删
    assert client.delete(f"/api/v1/objects/{space['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/floors/{floor['id']}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/buildings/{bid}", headers=headers).json()["floors"] == []


def test_spaces_doors_and_connections(accounts):
    _, headers, pid = _setup_project(accounts, "sp")
    client = accounts.client
    bid = _create_building(client, headers, pid)["id"]
    f1 = _create_floor(client, headers, bid, name="1F", level=1, anchor=ANCHOR_AFFINE_A)
    f2 = _create_floor(client, headers, bid, name="2F", level=2, anchor=ANCHOR_AFFINE_A)

    def create_space(floor_id, name, stype, geom=ROOM_A) -> dict:
        resp = client.post(
            f"/api/v1/floors/{floor_id}/spaces",
            headers=headers,
            json={"name": name, "space_type": stype, "local_geometry": geom},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    space_a = create_space(f1["id"], "101 室", "room", ROOM_A)
    space_b = create_space(f1["id"], "走廊", "corridor", ROOM_B)
    # space_type 为建议值非封闭枚举：自定义类型可写入
    custom = create_space(f1["id"], "设备区", "equipment_zone", ROOM_C)
    assert custom["professional"]["space"]["space_type"] == "equipment_zone"
    space_d = create_space(f2["id"], "201 室", "room", ROOM_A)
    space_e = create_space(f2["id"], "202 室", "shop", ROOM_B)

    # 10.2 PATCH 空间
    patched = client.patch(
        f"/api/v1/spaces/{space_a['id']}",
        headers=headers,
        json={
            "name": "101 办公室",
            "space_type": "shop",
            "local_geometry": _rect(0, 0, 12, 8),
            "expected_version": 1,
        },
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["name"] == "101 办公室"
    assert body["professional"]["space"]["space_type"] == "shop"
    assert body["professional"]["space"]["area_m2"] == 96.0
    assert body["version"] == 2

    stale = client.patch(
        f"/api/v1/spaces/{space_a['id']}",
        headers=headers,
        json={"name": "旧版本", "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "OBJECT_VERSION_CONFLICT"

    bad_geom = client.patch(
        f"/api/v1/spaces/{space_b['id']}",
        headers=headers,
        json={
            "local_geometry": {"type": "Point", "coordinates": [1, 1]},
            "expected_version": 1,
        },
    )
    assert bad_geom.status_code == 422
    assert bad_geom.json()["code"] == "GEOMETRY_INVALID"

    # 10.3 门
    door_resp = client.post(
        f"/api/v1/floors/{f1['id']}/doors",
        headers=headers,
        json={
            "local_geometry": {"type": "Point", "coordinates": [10, 4]},
            "space_a_id": space_a["id"],
            "space_b_id": space_b["id"],
            "is_entrance": True,
            "opening_status": "open",
        },
    )
    assert door_resp.status_code == 201, door_resp.text
    door = door_resp.json()
    assert door["name"] == "入口"  # is_entrance 默认名
    assert door["professional"]["door"]["opening_status"] == "open"
    assert door["professional"]["door"]["space_a_id"] == space_a["id"]
    assert door["professional"]["door"]["floor_id"] == f1["id"]
    assert door["floor_id"] == f1["id"]

    plain_door = client.post(
        f"/api/v1/floors/{f1['id']}/doors",
        headers=headers,
        json={"local_geometry": {"type": "Point", "coordinates": [0, 0]}},
    )
    assert plain_door.status_code == 201
    assert plain_door.json()["name"] == "门"
    assert plain_door.json()["professional"]["door"]["is_entrance"] is False

    # 门引用跨楼层空间 → 422
    cross_door = client.post(
        f"/api/v1/floors/{f1['id']}/doors",
        headers=headers,
        json={
            "local_geometry": {"type": "Point", "coordinates": [1, 1]},
            "space_a_id": space_d["id"],
        },
    )
    assert cross_door.status_code == 422
    same_door = client.post(
        f"/api/v1/floors/{f1['id']}/doors",
        headers=headers,
        json={
            "local_geometry": {"type": "Point", "coordinates": [1, 1]},
            "space_a_id": space_b["id"],
            "space_b_id": space_b["id"],
        },
    )
    assert same_door.status_code == 422

    # 10.4 同层连接
    conn_resp = client.post(
        f"/api/v1/floors/{f1['id']}/connections",
        headers=headers,
        json={
            "space_a_id": space_a["id"],
            "space_b_id": space_b["id"],
            "connection_type": "passage",
        },
    )
    assert conn_resp.status_code == 201, conn_resp.text
    connection = conn_resp.json()
    assert connection["floor_id"] == f1["id"]
    assert connection["connection_type"] == "passage"
    assert connection["is_open"] is True

    dup = client.post(
        f"/api/v1/floors/{f1['id']}/connections",
        headers=headers,
        json={"space_a_id": space_b["id"], "space_b_id": space_a["id"]},
    )
    assert dup.status_code == 422
    same = client.post(
        f"/api/v1/floors/{f1['id']}/connections",
        headers=headers,
        json={"space_a_id": space_a["id"], "space_b_id": space_a["id"]},
    )
    assert same.status_code == 422

    cross = client.post(
        f"/api/v1/floors/{f1['id']}/connections",
        headers=headers,
        json={"space_a_id": space_a["id"], "space_b_id": space_d["id"]},
    )
    assert cross.status_code == 422
    assert cross.json()["code"] == "CONNECTION_CROSS_FLOOR"

    listed = client.get(f"/api/v1/floors/{f1['id']}/connections", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    patched_conn = client.patch(
        f"/api/v1/connections/{connection['id']}",
        headers=headers,
        json={"is_open": False},
    )
    assert patched_conn.status_code == 200
    assert patched_conn.json()["is_open"] is False
    empty_patch = client.patch(
        f"/api/v1/connections/{connection['id']}", headers=headers, json={}
    )
    assert empty_patch.status_code == 422

    assert (
        client.delete(f"/api/v1/connections/{connection['id']}", headers=headers).status_code
        == 204
    )
    assert client.delete(f"/api/v1/connections/{connection['id']}", headers=headers).status_code == 404
    assert client.get(f"/api/v1/floors/{f1['id']}/connections", headers=headers).json() == []

    # 第二层内可建连接
    conn2 = client.post(
        f"/api/v1/floors/{f2['id']}/connections",
        headers=headers,
        json={"space_a_id": space_d["id"], "space_b_id": space_e["id"]},
    )
    assert conn2.status_code == 201

    # 有对象时楼层不得删除
    blocked = client.delete(f"/api/v1/floors/{f2['id']}", headers=headers)
    assert blocked.status_code == 422
    assert blocked.json()["details"]["objects"] == 2

    # 越权
    other = accounts.register(prefix="so")
    other_headers = accounts.auth_headers(other)
    assert (
        client.post(
            f"/api/v1/floors/{f1['id']}/spaces",
            headers=other_headers,
            json={"name": "X", "space_type": "room", "local_geometry": ROOM_A},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/floors/{f1['id']}/connections", headers=other_headers
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/connectors/{uuid.uuid4()}",
            headers=other_headers,
            json={"is_open": False, "expected_version": 1},
        ).status_code
        == 404
    )


def test_connectors_flow(accounts):
    _, headers, pid = _setup_project(accounts, "cn")
    client = accounts.client
    bid = _create_building(client, headers, pid)["id"]
    floors = {
        level: _create_floor(
            client, headers, bid, name=f"{level}F", level=level, anchor=ANCHOR_AFFINE_A
        )
        for level in (-1, 1, 2)
    }
    base_positions = [
        {"level_index": -1, "x": 12, "y": 8},
        {"level_index": 1, "x": 12, "y": 8},
        {"level_index": 2, "x": 12, "y": 8},
    ]

    # 10.5 创建电梯
    resp = client.post(
        f"/api/v1/buildings/{bid}/connectors",
        headers=headers,
        json={
            "connector_type": "elevator",
            "floor_ids": [-1, 1, 2],
            "positions": base_positions,
            "accessible": True,
        },
    )
    assert resp.status_code == 201, resp.text
    elevator = resp.json()
    assert elevator["name"] == "电梯"
    assert elevator["floor_ids"] == [-1, 1, 2]
    assert [p["level_index"] for p in elevator["positions"]] == [-1, 1, 2]
    assert elevator["from_pos"]["level_index"] == -1
    assert elevator["to_pos"]["level_index"] == 2
    assert elevator["version"] == 1

    # 派生点几何 = 首层落点经该层锚定（12,8 → 121.412, 31.208）
    with SessionLocal() as db:
        obj = db.get(MapObject, uuid.UUID(elevator["id"]))
        assert obj is not None
        point = to_shape(obj.geom)
        assert abs(point.x - 121.412) < 1e-6
        assert abs(point.y - 31.208) < 1e-6
        row = db.get(Connector, uuid.UUID(elevator["id"]))
        assert row is not None
        assert row.positions == base_positions

    # 10.7 连接器列表：按建筑查询、未登录 401、他人无权 403、建筑不存在 404
    listed = client.get(f"/api/v1/buildings/{bid}/connectors", headers=headers)
    assert listed.status_code == 200, listed.text
    listed_rows = listed.json()
    assert [item["id"] for item in listed_rows] == [elevator["id"]]
    assert listed_rows[0]["positions"] == base_positions
    assert listed_rows[0]["accessible"] is True
    assert listed_rows[0]["version"] == 1
    assert client.get(f"/api/v1/buildings/{bid}/connectors").status_code == 401
    outsider = accounts.register(prefix="inout")
    denied = client.get(
        f"/api/v1/buildings/{bid}/connectors",
        headers=accounts.auth_headers(outsider),
    )
    assert denied.status_code == 403
    missing_building = client.get(
        f"/api/v1/buildings/{uuid.uuid4()}/connectors", headers=headers
    )
    assert missing_building.status_code == 404

    # positions 与 floor_ids 不一致 / 楼层不存在 / 少于 2 层
    mismatch = client.post(
        f"/api/v1/buildings/{bid}/connectors",
        headers=headers,
        json={
            "connector_type": "stairs",
            "floor_ids": [-1, 1],
            "positions": base_positions[:1],
        },
    )
    assert mismatch.status_code == 422
    assert mismatch.json()["code"] == "CONNECTOR_FLOOR_MISSING"

    missing_floor = client.post(
        f"/api/v1/buildings/{bid}/connectors",
        headers=headers,
        json={
            "connector_type": "stairs",
            "floor_ids": [1, 9],
            "positions": [
                {"level_index": 1, "x": 0, "y": 0},
                {"level_index": 9, "x": 0, "y": 0},
            ],
        },
    )
    assert missing_floor.status_code == 422
    assert missing_floor.json()["details"]["missing_levels"] == [9]

    single = client.post(
        f"/api/v1/buildings/{bid}/connectors",
        headers=headers,
        json={
            "connector_type": "stairs",
            "floor_ids": [1],
            "positions": [{"level_index": 1, "x": 0, "y": 0}],
        },
    )
    assert single.status_code == 422

    # 9.6 被连接器引用的楼层不可删
    blocked = client.delete(f"/api/v1/floors/{floors[2]['id']}", headers=headers)
    assert blocked.status_code == 422
    assert elevator["id"] in blocked.json()["details"]["connectors"]

    # 10.6 PATCH：属性 + 乐观锁
    cid = elevator["id"]
    patched = client.patch(
        f"/api/v1/connectors/{cid}",
        headers=headers,
        json={"accessible": True, "is_open": False, "expected_version": 1},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["is_open"] is False
    assert patched.json()["version"] == 2

    stale = client.patch(
        f"/api/v1/connectors/{cid}",
        headers=headers,
        json={"is_open": True, "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "OBJECT_VERSION_CONFLICT"
    assert stale.json()["details"]["latest_version"] == 2

    # 只改 floor_ids 去掉 -1 层（positions 取存储值子集）→ 需要同时给 positions 或自动过滤？
    # 这里显式同时传 floor_ids 与 positions
    shrunk = client.patch(
        f"/api/v1/connectors/{cid}",
        headers=headers,
        json={
            "floor_ids": [1, 2],
            "positions": base_positions[1:],
            "expected_version": 2,
        },
    )
    assert shrunk.status_code == 200, shrunk.text
    assert shrunk.json()["floor_ids"] == [1, 2]
    assert shrunk.json()["from_pos"]["level_index"] == 1
    assert shrunk.json()["to_pos"]["level_index"] == 2
    assert shrunk.json()["version"] == 3

    # 仅传 floor_ids（positions 省略）→ 存储 positions 与 floor_ids 不一致 → 422
    only_floor_ids = client.patch(
        f"/api/v1/connectors/{cid}",
        headers=headers,
        json={"floor_ids": [1, 2, -1], "expected_version": 3},
    )
    assert only_floor_ids.status_code == 422
    assert only_floor_ids.json()["code"] == "CONNECTOR_FLOOR_MISSING"

    # -1 层不再被引用 → 空楼层可删
    assert client.delete(f"/api/v1/floors/{floors[-1]['id']}", headers=headers).status_code == 204

    # 楼层 level_index 变更（2 → 5）同步连接器 floor_ids/positions
    moved_floor = client.patch(
        f"/api/v1/floors/{floors[2]['id']}",
        headers=headers,
        json={"level_index": 5, "expected_version": 1},
    )
    assert moved_floor.status_code == 200, moved_floor.text
    after_move = client.patch(
        f"/api/v1/connectors/{cid}",
        headers=headers,
        json={"bidirectional": False, "expected_version": 3},
    )
    assert after_move.status_code == 200, after_move.text
    assert after_move.json()["floor_ids"] == [1, 5]
    assert [p["level_index"] for p in after_move.json()["positions"]] == [1, 5]
    assert after_move.json()["to_pos"]["level_index"] == 5
    assert after_move.json()["bidirectional"] is False
    assert after_move.json()["version"] == 4


def test_indoor_reference_guards(accounts):
    _, headers, pid = _setup_project(accounts, "gd")
    client = accounts.client
    bid = _create_building(client, headers, pid)["id"]
    f1 = _create_floor(client, headers, bid, name="1F", level=1, anchor=ANCHOR_AFFINE_A)
    f2 = _create_floor(client, headers, bid, name="2F", level=2, anchor=ANCHOR_AFFINE_A)

    def create_space(floor_id, name, geom) -> dict:
        resp = client.post(
            f"/api/v1/floors/{floor_id}/spaces",
            headers=headers,
            json={"name": name, "space_type": "room", "local_geometry": geom},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    space_a = create_space(f1["id"], "101", ROOM_A)
    space_b = create_space(f1["id"], "102", ROOM_B)
    space_c = create_space(f2["id"], "201", ROOM_A)

    conn = client.post(
        f"/api/v1/floors/{f1['id']}/connections",
        headers=headers,
        json={"space_a_id": space_a["id"], "space_b_id": space_b["id"]},
    ).json()
    door = client.post(
        f"/api/v1/floors/{f1['id']}/doors",
        headers=headers,
        json={
            "local_geometry": {"type": "Point", "coordinates": [10, 4]},
            "space_a_id": space_a["id"],
            "space_b_id": space_b["id"],
        },
    ).json()

    # 1) 空间被门 / 同层连接引用 → 8.5 删除 422，details 给出计数
    blocked = client.delete(f"/api/v1/objects/{space_a['id']}", headers=headers)
    assert blocked.status_code == 422
    assert blocked.json()["code"] == "VALIDATION_ERROR"
    assert blocked.json()["details"] == {"doors": 1, "connections": 1}
    blocked_b = client.delete(f"/api/v1/objects/{space_b['id']}", headers=headers)
    assert blocked_b.status_code == 422
    assert blocked_b.json()["details"] == {"doors": 1, "connections": 1}

    # 无引用的空间可删
    assert client.delete(f"/api/v1/objects/{space_c['id']}", headers=headers).status_code == 204

    # 2) 门无入向引用可直接删；删门后空间仅被连接引用
    assert client.delete(f"/api/v1/objects/{door['id']}", headers=headers).status_code == 204
    after_door = client.delete(f"/api/v1/objects/{space_a['id']}", headers=headers)
    assert after_door.status_code == 422
    assert after_door.json()["details"] == {"connections": 1}

    # 3) 删除连接后空间释放
    assert client.delete(f"/api/v1/connections/{conn['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/objects/{space_a['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/v1/objects/{space_b['id']}", headers=headers).status_code == 204

    # 4) 门引用跨楼层空间 → 8.2 创建与 8.4 更新均 422
    space_a2 = create_space(f1["id"], "103", ROOM_A)
    space_c2 = create_space(f2["id"], "202", ROOM_B)
    door_type_id = _platform_type_id(client, headers, "door")
    bad_door = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={
            "object_type_id": door_type_id,
            "name": "跨层门",
            "floor_id": f1["id"],
            "local_geometry": {"type": "Point", "coordinates": [1, 1]},
            "professional": {"door": {"space_a_id": space_c2["id"]}},
        },
    )
    assert bad_door.status_code == 422
    assert "同一楼层" in bad_door.json()["message"]

    door2 = client.post(
        f"/api/v1/floors/{f1['id']}/doors",
        headers=headers,
        json={
            "local_geometry": {"type": "Point", "coordinates": [2, 2]},
            "space_a_id": space_a2["id"],
        },
    ).json()
    bad_patch = client.patch(
        f"/api/v1/objects/{door2['id']}",
        headers=headers,
        json={
            "professional": {"door": {"space_b_id": space_c2["id"]}},
            "expected_version": 1,
        },
    )
    assert bad_patch.status_code == 422
    assert "同一楼层" in bad_patch.json()["message"]


def test_building_children_and_connector_guards(accounts):
    _, headers, pid = _setup_project(accounts, "gc")
    client = accounts.client
    bid = _create_building(client, headers, pid)["id"]
    _create_floor(client, headers, bid, name="1F", level=1, anchor=ANCHOR_AFFINE_A)
    _create_floor(client, headers, bid, name="2F", level=2, anchor=ANCHOR_AFFINE_A)

    # 5) 通用子对象守卫：建筑的 building_entrance 子对象存在时不可删建筑
    empty = _create_building(client, headers, pid, name="无楼层楼")
    entrance_type_id = _platform_type_id(client, headers, "building_entrance")
    entrance = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={
            "object_type_id": entrance_type_id,
            "name": "南门",
            "geometry": {"type": "Point", "coordinates": [121.41, 31.2]},
            "parent_id": empty["id"],
        },
    )
    assert entrance.status_code == 201, entrance.text
    blocked_empty = client.delete(f"/api/v1/objects/{empty['id']}", headers=headers)
    assert blocked_empty.status_code == 422
    assert blocked_empty.json()["details"] == {"children": 1}
    assert (
        client.delete(f"/api/v1/objects/{entrance.json()['id']}", headers=headers).status_code == 204
    )
    assert client.delete(f"/api/v1/objects/{empty['id']}", headers=headers).status_code == 204

    # 6) 连接器守卫：8.2 不可创建 connector 类型；8.4 不可改几何；8.7 不可恢复
    connector_resp = client.post(
        f"/api/v1/buildings/{bid}/connectors",
        headers=headers,
        json={
            "connector_type": "stairs",
            "floor_ids": [1, 2],
            "positions": [
                {"level_index": 1, "x": 5, "y": 5},
                {"level_index": 2, "x": 5, "y": 5},
            ],
        },
    )
    assert connector_resp.status_code == 201, connector_resp.text
    connector = connector_resp.json()
    connector_type_id = _platform_type_id(client, headers, "connector")
    via_objects = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={
            "object_type_id": connector_type_id,
            "name": "野连接器",
            "geometry": {"type": "Point", "coordinates": [121.41, 31.2]},
        },
    )
    assert via_objects.status_code == 422
    assert "10.5" in via_objects.json()["message"]

    geom_patch = client.patch(
        f"/api/v1/objects/{connector['id']}",
        headers=headers,
        json={
            "geometry": {"type": "Point", "coordinates": [121.42, 31.21]},
            "expected_version": 1,
        },
    )
    assert geom_patch.status_code == 422
    name_patch = client.patch(
        f"/api/v1/objects/{connector['id']}",
        headers=headers,
        json={"name": "东楼梯", "expected_version": 1},
    )
    assert name_patch.status_code == 200
    assert name_patch.json()["version"] == 2

    restore = client.post(f"/api/v1/objects/{connector['id']}/restore/1", headers=headers)
    assert restore.status_code == 422


def test_floor_plane_size_base_map_calibration(accounts):
    """9.4 plane_size 扩展 base_map 底图校准摆放：持久化、清理与非法参数校验。"""
    _, headers, pid = _setup_project(accounts, "bm")
    client = accounts.client
    bid = _create_building(client, headers, pid)["id"]
    floor = _create_floor(
        client,
        headers,
        bid,
        name="1F",
        level=1,
        plane_size={"width_m": 40, "height_m": 30},
    )
    placement = {
        "center_x_m": 20,
        "center_y_m": 15,
        "width_m": 38,
        "height_m": 28.5,
        "rotation_deg": 12.5,
    }
    updated = client.patch(
        f"/api/v1/floors/{floor['id']}",
        headers=headers,
        json={
            "expected_version": 1,
            "plane_size": {
                "width_m": 40,
                "height_m": 30,
                "base_map": placement,
            },
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["version"] == 2
    assert body["plane_size"]["width_m"] == 40.0
    assert body["plane_size"]["height_m"] == 30.0
    assert body["plane_size"]["base_map"] == placement

    # 9.2 建筑详情同样返回嵌套校准参数
    detail = client.get(f"/api/v1/buildings/{bid}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["floors"][0]["plane_size"]["base_map"] == placement

    # rotation_deg 省略默认 0.0
    default_rotation = client.patch(
        f"/api/v1/floors/{floor['id']}",
        headers=headers,
        json={
            "expected_version": 2,
            "plane_size": {
                "width_m": 40,
                "height_m": 30,
                "base_map": {
                    "center_x_m": 10,
                    "center_y_m": 8,
                    "width_m": 20,
                    "height_m": 10,
                },
            },
        },
    )
    assert default_rotation.status_code == 200, default_rotation.text
    assert default_rotation.json()["plane_size"]["base_map"]["rotation_deg"] == 0.0

    # 不带 base_map 的 plane_size 不残留 null 键
    cleared = client.patch(
        f"/api/v1/floors/{floor['id']}",
        headers=headers,
        json={"expected_version": 3, "plane_size": {"width_m": 40, "height_m": 30}},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["plane_size"] == {"width_m": 40.0, "height_m": 30.0}

    # 非法校准参数 → 422
    invalid_placements = [
        {"center_x_m": 0, "center_y_m": 0, "width_m": 0, "height_m": 10},
        {"center_x_m": 0, "center_y_m": 0, "width_m": 10, "height_m": -1},
        {"center_x_m": 0, "center_y_m": 0, "width_m": 10, "height_m": 10, "rotation_deg": 361},
        {"center_x_m": 0, "center_y_m": 0, "width_m": 10, "height_m": 10, "extra": 1},
        {"center_y_m": 0, "width_m": 10, "height_m": 10},
    ]
    for bad in invalid_placements:
        resp = client.patch(
            f"/api/v1/floors/{floor['id']}",
            headers=headers,
            json={
                "expected_version": 4,
                "plane_size": {"width_m": 40, "height_m": 30, "base_map": bad},
            },
        )
        assert resp.status_code == 422, (bad, resp.text)


def test_custom_indoor_object_via_generic_objects(accounts):
    """8.2 通用接口创建自定义室内对象/区域：floor_id + local_geometry、派生 geom 与守卫。"""
    _, headers, pid = _setup_project(accounts, "ci")
    client = accounts.client
    bid = _create_building(client, headers, pid)["id"]
    floor = _create_floor(client, headers, bid, name="1F", level=1, anchor=ANCHOR_AFFINE_A)

    type_resp = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "fire_zone", "name": "消防分区", "geometry_kind": "polygon", "attributes": []},
    )
    assert type_resp.status_code == 201, type_resp.text
    type_id = type_resp.json()["id"]

    local_geom = {
        "type": "Polygon",
        "coordinates": [[[0, 0], [10, 0], [10, 8], [0, 8], [0, 0]]],
    }
    created = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={
            "object_type_id": type_id,
            "name": "东区消防分区",
            "floor_id": floor["id"],
            "local_geometry": local_geom,
        },
    )
    assert created.status_code == 201, created.text
    obj = created.json()
    assert obj["floor_id"] == floor["id"]
    assert obj["geometry"] is None
    assert obj["local_geometry"]["type"] == "Polygon"
    assert obj["professional"] is None
    assert obj["version"] == 1

    # 派生 geom 参与 bbox 查询（anchor a=e=0.001, c=121.4, f=31.2）
    box = "121.4,31.2,121.41,31.21"
    listed = client.get(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        params={"bbox": box, "floor_id": floor["id"]},
    )
    assert listed.status_code == 200
    assert any(item["id"] == obj["id"] for item in listed.json()["items"])

    moved = client.patch(
        f"/api/v1/objects/{obj['id']}",
        headers=headers,
        json={
            "expected_version": 1,
            "local_geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [12, 0], [12, 9], [0, 9], [0, 0]]],
            },
        },
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["version"] == 2

    bad = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={
            "object_type_id": type_id,
            "name": "点",
            "floor_id": floor["id"],
            "local_geometry": {"type": "Point", "coordinates": [1, 1]},
        },
    )
    assert bad.status_code == 422
    assert bad.json()["code"] == "GEOMETRY_INVALID"

    assert client.delete(f"/api/v1/objects/{obj['id']}", headers=headers).status_code == 204
