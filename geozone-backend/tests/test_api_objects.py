"""地图对象模块集成测试（接口 8.1~8.9）：CRUD、属性/几何校验、专业属性、编辑锁、离线同步。"""

from __future__ import annotations

import uuid

from app.core.database import SessionLocal
from app.models.indoor import Floor

VALID_POLY = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.0]]],
}
POLY_2 = {
    "type": "Polygon",
    "coordinates": [[[120.2, 30.2], [120.3, 30.2], [120.3, 30.3], [120.2, 30.2]]],
}
POINT = {"type": "Point", "coordinates": [120.1, 30.1]}
LINE = {"type": "LineString", "coordinates": [[120.0, 30.0], [120.2, 30.1]]}
LOCAL_SPACE = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [10, 0], [10, 5], [0, 5], [0, 0]]],
}
LOCAL_SPACE_BIG = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [20, 0], [20, 10], [0, 10], [0, 0]]],
}
BOWTIE = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]],
}
SWAPPED = {
    "type": "Polygon",
    "coordinates": [[[30.0, 120.0], [30.1, 120.0], [30.1, 120.1], [30.0, 120.0]]],
}


def _setup(accounts, prefix: str, *, team_with: dict | None = None):
    owner = accounts.register(prefix=prefix, nickname="负责人")
    client = accounts.client
    headers = accounts.auth_headers(owner)
    if team_with is None:
        ws = client.get("/api/v1/workspaces", headers=headers).json()
        ws_id = next(i["id"] for i in ws["items"] if i["type"] == "personal")
    else:
        ws_id = client.post(
            "/api/v1/workspaces", headers=headers, json={"name": "团队"}
        ).json()["id"]
        client.post(
            f"/api/v1/workspaces/{ws_id}/members",
            headers=headers,
            json={"username_or_email": team_with["email"], "role": "editor"},
        )
    project = client.post(
        "/api/v1/projects", headers=headers, json={"workspace_id": ws_id, "name": "对象项目"}
    ).json()
    return owner, ws_id, project["id"]


def _create_type(accounts, headers, pid: str, code: str, geometry_kind: str, attributes=None) -> dict:
    resp = accounts.client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": code,
            "name": code,
            "geometry_kind": geometry_kind,
            "attributes": attributes or [],
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_object(accounts, headers, pid: str, payload: dict) -> dict:
    resp = accounts.client.post(
        f"/api/v1/projects/{pid}/objects", headers=headers, json=payload
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_object_create_validation_and_list_chunk(accounts):
    owner, _, pid = _setup(accounts, "ob")
    client = accounts.client
    headers = accounts.auth_headers(owner)
    obj_type = _create_type(
        accounts,
        headers,
        pid,
        "farm_plot",
        "polygon",
        [
            {"key": "title", "label": "标题", "field_type": "text", "required": True},
            {"key": "area", "label": "面积", "field_type": "number"},
            {
                "key": "stage",
                "label": "阶段",
                "field_type": "enum_single",
                "options": ["seed", "grow"],
            },
            {"key": "flag", "label": "标记", "field_type": "bool"},
        ],
    )
    type_id = obj_type["id"]

    base = {
        "object_type_id": type_id,
        "name": "3 号温室",
        "geometry": VALID_POLY,
        "custom_attributes": {
            "title": "温室",
            "area": 12.5,
            "stage": "seed",
            "flag": True,
        },
    }

    def bad(payload: dict) -> tuple[int, dict]:
        resp = client.post(f"/api/v1/projects/{pid}/objects", headers=headers, json=payload)
        return resp.status_code, resp.json()

    # 属性校验
    status, body = bad({**base, "custom_attributes": {"area": 1}})
    assert status == 422 and body["code"] == "ATTRIBUTE_VALIDATION_FAILED"
    assert body["details"]["field"] == "title"

    status, body = bad({**base, "custom_attributes": {"title": "t", "unknown": 1}})
    assert status == 422 and body["code"] == "ATTRIBUTE_VALIDATION_FAILED"
    assert body["details"]["field"] == "unknown"

    status, body = bad({**base, "custom_attributes": {"title": "t", "area": "abc"}})
    assert status == 422 and body["details"]["field"] == "area"

    status, body = bad({**base, "custom_attributes": {"title": "t", "stage": "bad"}})
    assert status == 422 and body["details"]["field"] == "stage"

    # 几何校验
    no_geom = {k: v for k, v in base.items() if k != "geometry"}
    status, body = bad(no_geom)
    assert status == 422 and body["code"] == "GEOMETRY_INVALID"

    status, body = bad({**base, "geometry": POINT})
    assert status == 422 and body["code"] == "GEOMETRY_INVALID"

    status, body = bad({**base, "geometry": BOWTIE})
    assert status == 422 and body["code"] == "GEOMETRY_INVALID"
    assert body["details"]["coordinate"] == [0.5, 0.5]

    status, body = bad({**base, "geometry": SWAPPED})
    assert status == 422 and body["code"] == "SRID_MISMATCH"

    status, body = bad({**base, "local_geometry": VALID_POLY})
    assert status == 422 and body["code"] == "GEOMETRY_INVALID"

    # 关联引用校验
    for field in ("layer_id", "region_id", "parent_id"):
        status, body = bad({**base, field: str(uuid.uuid4())})
        assert status == 404 and body["code"] == "NOT_FOUND"

    # 合法创建
    created = _create_object(accounts, headers, pid, {**base, "tags": ["温室"], "style": {"c": "#0f0"}})
    assert created["project_id"] == pid
    assert created["version"] == 1
    assert created["geometry"]["type"] == "Polygon"
    assert created["local_geometry"] is None
    assert created["floor_id"] is None
    assert created["description"] == ""
    assert created["professional"] is None
    assert created["status"] == "draft"
    assert created["visibility"] == "private"
    assert created["tags"] == ["温室"]
    assert created["custom_attributes"]["title"] == "温室"
    assert created["owner_id"] == owner["id"]

    # attributes_bypass 跳过自定义字段校验
    bypassed = _create_object(
        accounts,
        headers,
        pid,
        {**base, "name": "绕过对象", "custom_attributes": {"whatever": 1}, "attributes_bypass": True},
    )
    assert bypassed["custom_attributes"] == {"whatever": 1}

    # 分块下发：信封 + ETag + X-Total-Count + next_since
    listed = client.get(f"/api/v1/projects/{pid}/objects", headers=headers)
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2
    assert body["next_since"]
    etag = listed.headers["ETag"]
    assert etag.startswith('"') and listed.headers["X-Total-Count"] == "2"

    # If-None-Match → 304
    cached = client.get(
        f"/api/v1/projects/{pid}/objects", headers={**headers, "If-None-Match": etag}
    )
    assert cached.status_code == 304
    assert cached.headers["ETag"] == etag
    assert cached.content == b""

    # 过滤：q / type（code 与 id）/ bbox / updated_since
    assert client.get(
        f"/api/v1/projects/{pid}/objects?q=温室", headers=headers
    ).json()["total"] == 1
    assert client.get(
        f"/api/v1/projects/{pid}/objects?type=farm_plot", headers=headers
    ).json()["total"] == 2
    assert client.get(
        f"/api/v1/projects/{pid}/objects?type={type_id}", headers=headers
    ).json()["total"] == 2
    assert client.get(
        f"/api/v1/projects/{pid}/objects?type=no_such", headers=headers
    ).json()["total"] == 0
    bbox_hit = client.get(
        f"/api/v1/projects/{pid}/objects?bbox=120.01,30.01,120.02,30.02", headers=headers
    ).json()
    assert bbox_hit["total"] == 2
    bbox_miss = client.get(
        f"/api/v1/projects/{pid}/objects?bbox=10,10,11,11", headers=headers
    ).json()
    assert bbox_miss["total"] == 0
    assert client.get(
        f"/api/v1/projects/{pid}/objects?updated_since=2099-01-01T00:00:00Z",
        headers=headers,
    ).json()["total"] == 0

    for bad_query in ("bbox=1,2,3", "bbox=0,0,200,10", "updated_since=not-a-time"):
        resp = client.get(f"/api/v1/projects/{pid}/objects?{bad_query}", headers=headers)
        assert resp.status_code == 422 and resp.json()["code"] == "VALIDATION_ERROR"

    # 单对象 ETag / 304
    single = client.get(f"/api/v1/objects/{created['id']}", headers=headers)
    assert single.status_code == 200
    assert single.headers["ETag"] == '"1"'
    single_cached = client.get(
        f"/api/v1/objects/{created['id']}",
        headers={**headers, "If-None-Match": '"1"'},
    )
    assert single_cached.status_code == 304

    # 越权：无项目权限且对象为私有草稿 → 403
    outsider = accounts.register(prefix="oc", nickname="外人")
    out_headers = accounts.auth_headers(outsider)
    assert client.get(f"/api/v1/objects/{created['id']}", headers=out_headers).status_code == 403
    assert (
        client.get(f"/api/v1/projects/{pid}/objects", headers=out_headers).status_code == 403
    )

    # public + published 对所有人可见（view）
    resp = client.patch(
        f"/api/v1/objects/{created['id']}",
        headers=headers,
        json={"visibility": "public", "status": "published", "expected_version": 1},
    )
    assert resp.status_code == 200 and resp.json()["version"] == 2
    assert client.get(f"/api/v1/objects/{created['id']}", headers=out_headers).status_code == 200
    out_list = client.get(f"/api/v1/projects/{pid}/objects", headers=out_headers)
    assert out_list.status_code == 200
    assert out_list.json()["total"] == 1
    assert out_list.json()["items"][0]["id"] == created["id"]
    assert (
        client.patch(
            f"/api/v1/objects/{created['id']}",
            headers=out_headers,
            json={"name": "越权", "expected_version": 2},
        ).status_code
        == 403
    )


def test_object_update_history_restore_delete(accounts):
    owner, _, pid = _setup(accounts, "ou")
    client = accounts.client
    headers = accounts.auth_headers(owner)
    obj_type = _create_type(
        accounts,
        headers,
        pid,
        "poi_plot",
        "polygon",
        [{"key": "title", "label": "标题", "field_type": "text", "required": True}],
    )
    obj = _create_object(
        accounts,
        headers,
        pid,
        {
            "object_type_id": obj_type["id"],
            "name": "初始名称",
            "geometry": VALID_POLY,
            "custom_attributes": {"title": "v1"},
        },
    )
    oid = obj["id"]

    # 乐观锁更新
    resp = client.patch(
        f"/api/v1/objects/{oid}", headers=headers, json={"name": "改名", "expected_version": 1}
    )
    assert resp.status_code == 200 and resp.json()["version"] == 2
    assert resp.json()["name"] == "改名"

    stale = client.patch(
        f"/api/v1/objects/{oid}", headers=headers, json={"name": "过期", "expected_version": 1}
    )
    assert stale.status_code == 409
    body = stale.json()
    assert body["code"] == "OBJECT_VERSION_CONFLICT"
    assert body["details"]["latest_version"] == 2
    assert body["details"]["latest_object"]["name"] == "改名"

    # 自定义属性整体替换校验
    resp = client.patch(
        f"/api/v1/objects/{oid}",
        headers=headers,
        json={"custom_attributes": {"title": "v2"}, "expected_version": 2},
    )
    assert resp.status_code == 200 and resp.json()["version"] == 3
    assert resp.json()["custom_attributes"] == {"title": "v2"}

    bad_attr = client.patch(
        f"/api/v1/objects/{oid}",
        headers=headers,
        json={"custom_attributes": {"nope": 1}, "expected_version": 3},
    )
    assert bad_attr.status_code == 422 and bad_attr.json()["details"]["field"] == "nope"
    bad_attr2 = client.patch(
        f"/api/v1/objects/{oid}",
        headers=headers,
        json={"custom_attributes": {}, "expected_version": 3},
    )
    assert bad_attr2.status_code == 422 and bad_attr2.json()["details"]["field"] == "title"

    # 几何更新
    resp = client.patch(
        f"/api/v1/objects/{oid}",
        headers=headers,
        json={"geometry": POLY_2, "expected_version": 3},
    )
    assert resp.status_code == 200 and resp.json()["version"] == 4
    assert resp.json()["geometry"]["coordinates"][0][0] == [120.2, 30.2]

    # 无变更字段：只校验版本，不递增
    noop = client.patch(
        f"/api/v1/objects/{oid}", headers=headers, json={"expected_version": 4}
    )
    assert noop.status_code == 200 and noop.json()["version"] == 4

    # 历史（edit_logs）
    history = client.get(f"/api/v1/objects/{oid}/history", headers=headers)
    assert history.status_code == 200
    logs = history.json()
    assert len(logs) == 4
    assert logs[0]["action"] == "update"
    assert "geometry" in (logs[0]["summary"] or {}).get("changed", [])
    assert logs[-1]["action"] == "create"
    assert logs[-1]["version"] == 1

    # 恢复到 v1：生成新版本 5
    restored = client.post(f"/api/v1/objects/{oid}/restore/1", headers=headers)
    assert restored.status_code == 200, restored.text
    body = restored.json()
    assert body["version"] == 5
    assert body["name"] == "初始名称"
    assert body["custom_attributes"] == {"title": "v1"}
    assert body["geometry"]["coordinates"][0][0] == [120.0, 30.0]
    history = client.get(f"/api/v1/objects/{oid}/history", headers=headers).json()
    assert history[0]["action"] == "restore"
    assert history[0]["summary"]["target_version"] == 1
    # 恢复到当前版本 → 幂等返回
    same = client.post(f"/api/v1/objects/{oid}/restore/5", headers=headers)
    assert same.status_code == 200 and same.json()["version"] == 5
    # 不存在版本
    assert client.post(f"/api/v1/objects/{oid}/restore/99", headers=headers).status_code == 404
    assert client.post(f"/api/v1/objects/{oid}/restore/0", headers=headers).status_code == 404

    # 删除（软删）
    assert client.delete(f"/api/v1/objects/{oid}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/objects/{oid}", headers=headers).status_code == 404
    assert client.get(f"/api/v1/objects/{oid}/history", headers=headers).status_code == 404
    assert client.get(f"/api/v1/projects/{pid}/objects", headers=headers).json()["total"] == 0
    assert client.delete(f"/api/v1/objects/{oid}", headers=headers).status_code == 404


def test_professional_objects_and_indoor_anchor(accounts):
    owner, _, pid = _setup(accounts, "op")
    client = accounts.client
    headers = accounts.auth_headers(owner)

    road_type = _create_type(accounts, headers, pid, "road", "line")
    building_type = _create_type(accounts, headers, pid, "building", "polygon")
    space_type = _create_type(accounts, headers, pid, "space", "polygon")
    door_type = _create_type(accounts, headers, pid, "door", "point")
    zone_type = _create_type(accounts, headers, pid, "zone", "polygon")

    def post(payload: dict):
        return client.post(f"/api/v1/projects/{pid}/objects", headers=headers, json=payload)

    # 道路：缺少 road_class / professional 键不匹配 / 几何类型不匹配
    assert post({"object_type_id": road_type["id"], "name": "路", "geometry": LINE}).status_code == 422
    assert (
        post(
            {
                "object_type_id": road_type["id"],
                "name": "路",
                "geometry": LINE,
                "professional": {"building": {"building_type": "x"}},
            }
        ).status_code
        == 422
    )
    assert (
        post(
            {
                "object_type_id": road_type["id"],
                "name": "路",
                "geometry": VALID_POLY,
                "professional": {"road": {"road_class": "village"}},
            }
        ).status_code
        == 422
    )

    road = post(
        {
            "object_type_id": road_type["id"],
            "name": "村道",
            "geometry": LINE,
            "professional": {"road": {"road_class": "village", "width_m": 3.5}},
        }
    ).json()
    pro = road["professional"]["road"]
    assert pro["road_class"] == "village"
    assert pro["width_m"] == 3.5
    assert pro["direction"] == "two_way"
    assert pro["verified_status"] == "unverified"
    assert pro["data_source"] == "user"
    assert pro["surface"] is None

    # PATCH professional 部分更新
    patched = client.patch(
        f"/api/v1/objects/{road['id']}",
        headers=headers,
        json={
            "professional": {"road": {"surface": "earth", "direction": "one_way_forward"}},
            "expected_version": 1,
        },
    )
    assert patched.status_code == 200, patched.text
    pro2 = patched.json()["professional"]["road"]
    assert pro2["surface"] == "earth"
    assert pro2["direction"] == "one_way_forward"
    assert pro2["road_class"] == "village" and pro2["width_m"] == 3.5

    # 建筑 + 楼层（为室内对象准备锚定：1m = 1e-5 度）
    building = post(
        {
            "object_type_id": building_type["id"],
            "name": "商场",
            "geometry": VALID_POLY,
            "professional": {
                "building": {"building_type": "mall", "address": "某路 1 号"}
            },
        }
    ).json()
    assert building["professional"]["building"]["building_type"] == "mall"
    assert building["professional"]["building"]["address"] == "某路 1 号"

    with SessionLocal() as db:
        floor = Floor(
            building_id=uuid.UUID(building["id"]),
            name="1F",
            level_index=1,
            anchor={"a": 1e-5, "b": 0, "c": 120.0, "d": 0, "e": 1e-5, "f": 30.0},
            plane_size={"width_m": 100, "height_m": 100},
        )
        db.add(floor)
        db.commit()
        floor_id = str(floor.id)

    # 空间：室内 local_geometry + 自动派生 geom + area_m2 计算
    space = post(
        {
            "object_type_id": space_type["id"],
            "name": "101 房间",
            "floor_id": floor_id,
            "local_geometry": LOCAL_SPACE,
            "professional": {"space": {"space_type": "room"}},
        }
    ).json()
    assert space["floor_id"] == floor_id
    assert space["geometry"] is None
    assert space["local_geometry"]["type"] == "Polygon"
    sp = space["professional"]["space"]
    assert sp["space_type"] == "room"
    assert sp["area_m2"] == 50.0
    assert sp["floor_id"] == floor_id

    # 室内分块：floor_id 过滤 + 派生 geom 参与 bbox
    by_floor = client.get(
        f"/api/v1/projects/{pid}/objects?floor_id={floor_id}", headers=headers
    ).json()
    assert by_floor["total"] == 1 and by_floor["items"][0]["id"] == space["id"]
    by_bbox = client.get(
        f"/api/v1/projects/{pid}/objects?bbox=120.00001,30.00001,120.00004,30.00004",
        headers=headers,
    ).json()
    assert any(item["id"] == space["id"] for item in by_bbox["items"])

    # space 必须室内
    bad_space = post(
        {
            "object_type_id": space_type["id"],
            "name": "无楼层",
            "geometry": VALID_POLY,
            "professional": {"space": {"space_type": "room"}},
        }
    )
    assert bad_space.status_code == 422 and bad_space.json()["code"] == "VALIDATION_ERROR"

    # 自定义室内区域（非专业表类型）走通用对象
    zone = post(
        {
            "object_type_id": zone_type["id"],
            "name": "设备区",
            "floor_id": floor_id,
            "local_geometry": LOCAL_SPACE,
        }
    )
    assert zone.status_code == 201, zone.text
    assert zone.json()["professional"] is None
    assert zone.json()["geometry"] is None and zone.json()["floor_id"] == floor_id

    # 空间更新 local_geometry → area_m2 重算
    resized = client.patch(
        f"/api/v1/objects/{space['id']}",
        headers=headers,
        json={"local_geometry": LOCAL_SPACE_BIG, "expected_version": 1},
    )
    assert resized.status_code == 200, resized.text
    assert resized.json()["professional"]["space"]["area_m2"] == 200.0
    assert resized.json()["version"] == 2

    # 空间回滚到 v1 → 面积与几何恢复
    restored_space = client.post(f"/api/v1/objects/{space['id']}/restore/1", headers=headers)
    assert restored_space.status_code == 200, restored_space.text
    body = restored_space.json()
    assert body["version"] == 3
    assert body["professional"]["space"]["area_m2"] == 50.0
    assert body["local_geometry"]["coordinates"][0][2] == [10.0, 5.0]

    # 门：space_a_id 引用空间；非法引用报错
    door = post(
        {
            "object_type_id": door_type["id"],
            "name": "101 门",
            "floor_id": floor_id,
            "local_geometry": {"type": "Point", "coordinates": [5, 2]},
            "professional": {"door": {"space_a_id": space["id"]}},
        }
    )
    assert door.status_code == 201, door.text
    dp = door.json()["professional"]["door"]
    assert dp["space_a_id"] == space["id"]
    assert dp["is_entrance"] is False
    assert dp["opening_status"] == "unknown"
    assert dp["floor_id"] == floor_id

    bad_door = post(
        {
            "object_type_id": door_type["id"],
            "name": "坏门",
            "floor_id": floor_id,
            "local_geometry": {"type": "Point", "coordinates": [1, 1]},
            "professional": {"door": {"space_a_id": str(uuid.uuid4())}},
        }
    )
    assert bad_door.status_code == 422 and bad_door.json()["code"] == "VALIDATION_ERROR"

    # 道路回滚 v1 → professional 恢复
    restored_road = client.post(f"/api/v1/objects/{road['id']}/restore/1", headers=headers)
    assert restored_road.status_code == 200, restored_road.text
    pro3 = restored_road.json()["professional"]["road"]
    assert pro3["surface"] is None
    assert pro3["direction"] == "two_way"


def test_object_edit_lock_flow(accounts):
    member = accounts.register(prefix="lm", nickname="编辑")
    owner, _, pid = _setup(accounts, "lo", team_with=member)
    client = accounts.client
    owner_headers = accounts.auth_headers(owner)
    member_headers = accounts.auth_headers(member)
    outsider = accounts.register(prefix="lx", nickname="外人")

    obj_type = _create_type(accounts, owner_headers, pid, "poi", "point")
    obj = _create_object(
        accounts,
        owner_headers,
        pid,
        {"object_type_id": obj_type["id"], "name": "锁定对象", "geometry": POINT},
    )
    oid = obj["id"]

    # 无权限者不能加锁
    assert (
        client.post(
            f"/api/v1/objects/{oid}/lock", headers=accounts.auth_headers(outsider)
        ).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/objects/{uuid.uuid4()}/lock", headers=owner_headers).status_code
        == 404
    )

    # A 加锁
    lock = client.post(f"/api/v1/objects/{oid}/lock", headers=owner_headers)
    assert lock.status_code == 201
    token = lock.json()["lock_token"]
    assert token.startswith("lk_") and lock.json()["expires_in"] == 300

    # B 加锁 → 409 LOCK_HELD_BY_OTHER（含持锁人昵称与剩余秒数）
    conflict = client.post(f"/api/v1/objects/{oid}/lock", headers=member_headers)
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "LOCK_HELD_BY_OTHER"
    assert conflict.json()["details"]["holder"] == "负责人"
    assert conflict.json()["details"]["remaining_seconds"] > 0

    # 他人持锁时写入被拒；自己持锁未带 token 也被拒
    assert (
        client.patch(
            f"/api/v1/objects/{oid}",
            headers=member_headers,
            json={"name": "B 写入", "expected_version": 1},
        ).status_code
        == 409
    )
    no_token = client.patch(
        f"/api/v1/objects/{oid}",
        headers=owner_headers,
        json={"name": "A 无 token", "expected_version": 1},
    )
    assert no_token.status_code == 409
    assert no_token.json()["code"] == "LOCK_HELD_BY_OTHER"
    assert no_token.json()["details"]["reason"] == "lock_token_required"

    # 带正确 X-Lock-Token 写入成功
    ok = client.patch(
        f"/api/v1/objects/{oid}",
        headers={**owner_headers, "X-Lock-Token": token},
        json={"name": "A 持锁写入", "expected_version": 1},
    )
    assert ok.status_code == 200 and ok.json()["version"] == 2

    # 心跳续期：错误 token 409 / 正确（header、body 两种）200
    assert (
        client.put(
            f"/api/v1/objects/{oid}/lock",
            headers={**owner_headers, "X-Lock-Token": "lk_wrong"},
        ).status_code
        == 409
    )
    beat = client.put(
        f"/api/v1/objects/{oid}/lock",
        headers={**owner_headers, "X-Lock-Token": token},
    )
    assert beat.status_code == 200 and beat.json()["expires_in"] == 300
    beat_body = client.put(
        f"/api/v1/objects/{oid}/lock",
        headers=owner_headers,
        json={"lock_token": token},
    )
    assert beat_body.status_code == 200

    # 释放：错误 token 409 / 正确 204 / 重复释放 204
    assert (
        client.request(
            "DELETE",
            f"/api/v1/objects/{oid}/lock",
            headers={**owner_headers, "X-Lock-Token": "lk_wrong"},
        ).status_code
        == 409
    )
    assert (
        client.request(
            "DELETE",
            f"/api/v1/objects/{oid}/lock",
            headers={**owner_headers, "X-Lock-Token": token},
        ).status_code
        == 204
    )
    assert (
        client.request(
            "DELETE",
            f"/api/v1/objects/{oid}/lock",
            headers={**owner_headers, "X-Lock-Token": token},
        ).status_code
        == 204
    )

    # 释放后 B 可写入
    res = client.patch(
        f"/api/v1/objects/{oid}",
        headers=member_headers,
        json={"name": "B 写入", "expected_version": 2},
    )
    assert res.status_code == 200 and res.json()["version"] == 3

    # 重新加锁后：缺 token 的心跳/释放 → 422；释放可用 body 传 token
    lock2 = client.post(f"/api/v1/objects/{oid}/lock", headers=owner_headers).json()
    token2 = lock2["lock_token"]
    assert (
        client.put(f"/api/v1/objects/{oid}/lock", headers=owner_headers).status_code == 422
    )
    assert (
        client.request("DELETE", f"/api/v1/objects/{oid}/lock", headers=owner_headers).status_code
        == 422
    )
    release = client.request(
        "DELETE",
        f"/api/v1/objects/{oid}/lock",
        headers=owner_headers,
        json={"lock_token": token2},
    )
    assert release.status_code == 204


def test_sync_batch_create_update_delete_conflicts(accounts):
    owner, _, pid = _setup(accounts, "sy")
    client = accounts.client
    headers = accounts.auth_headers(owner)
    obj_type = _create_type(accounts, headers, pid, "sync_poi", "point")

    preset_id = str(uuid.uuid4())

    def batch(ops: list[dict], hdrs=None):
        return client.post(
            "/api/v1/sync/batch", headers=hdrs or headers, json={"operations": ops}
        )

    # create（客户端预生成 object_id）
    resp = batch(
        [
            {
                "client_op_id": "c-create-1",
                "action": "create",
                "object_id": preset_id,
                "payload": {
                    "project_id": pid,
                    "object_type_id": obj_type["id"],
                    "name": "同步点",
                    "geometry": POINT,
                },
            }
        ]
    )
    assert resp.status_code == 200, resp.text
    res = resp.json()["results"][0]
    assert res["status"] == "applied"
    assert res["object_id"] == preset_id
    assert res["new_version"] == 1

    # 同 client_op_id 重复提交 → duplicate
    dup = batch(
        [
            {
                "client_op_id": "c-create-1",
                "action": "create",
                "payload": {
                    "project_id": pid,
                    "object_type_id": obj_type["id"],
                    "name": "重复",
                    "geometry": POINT,
                },
            }
        ]
    ).json()["results"][0]
    assert dup["status"] == "duplicate"

    # update 过期 base_version → conflict + server_object
    conflict = batch(
        [
            {
                "client_op_id": "c-update-stale",
                "action": "update",
                "object_id": preset_id,
                "base_version": 99,
                "payload": {"name": "冲突名"},
            }
        ]
    ).json()["results"][0]
    assert conflict["status"] == "conflict"
    assert conflict["server_object"]["id"] == preset_id
    assert conflict["server_object"]["version"] == 1

    # update 正常 → applied new_version=2
    applied = batch(
        [
            {
                "client_op_id": "c-update-1",
                "action": "update",
                "object_id": preset_id,
                "base_version": 1,
                "payload": {"name": "同步点改"},
            }
        ]
    ).json()["results"][0]
    assert applied["status"] == "applied" and applied["new_version"] == 2

    # 混合批次：删除冲突 / 删除成功 / 正常新建 / 缺失 payload / 不存在对象 / 坐标越界
    mixed = batch(
        [
            {
                "client_op_id": "c-del-conflict",
                "action": "delete",
                "object_id": preset_id,
                "base_version": 1,
            },
            {
                "client_op_id": "c-del",
                "action": "delete",
                "object_id": preset_id,
                "base_version": 2,
            },
            {
                "client_op_id": "c-new-valid",
                "action": "create",
                "payload": {
                    "project_id": pid,
                    "object_type_id": obj_type["id"],
                    "name": "批量新点",
                    "geometry": POINT,
                },
            },
            {"client_op_id": "c-no-payload", "action": "create"},
            {
                "client_op_id": "c-update-missing",
                "action": "update",
                "object_id": str(uuid.uuid4()),
                "base_version": 1,
                "payload": {"name": "x"},
            },
            {
                "client_op_id": "c-bad-geom",
                "action": "create",
                "payload": {
                    "project_id": pid,
                    "object_type_id": obj_type["id"],
                    "name": "经纬度颠倒",
                    "geometry": {"type": "Point", "coordinates": [30, 120]},
                },
            },
        ]
    ).json()["results"]
    assert mixed[0]["status"] == "conflict"
    assert mixed[0]["server_object"]["version"] == 2
    assert mixed[1]["status"] == "applied" and mixed[1]["new_version"] is None
    assert mixed[2]["status"] == "applied" and mixed[2]["new_version"] == 1
    assert mixed[3]["status"] == "failed"
    assert mixed[3]["error"]["code"] == "VALIDATION_ERROR"
    assert mixed[4]["status"] == "failed"
    assert mixed[4]["error"]["code"] == "NOT_FOUND"
    assert mixed[5]["status"] == "failed"
    assert mixed[5]["error"]["code"] == "SRID_MISMATCH"

    # 失败后释放幂等键：同 client_op_id 修正后重提可成功
    retry = batch(
        [
            {
                "client_op_id": "c-no-payload",
                "action": "create",
                "payload": {
                    "project_id": pid,
                    "object_type_id": obj_type["id"],
                    "name": "重试成功",
                    "geometry": POINT,
                },
            }
        ]
    ).json()["results"][0]
    assert retry["status"] == "applied"
    assert retry["object_id"] and retry["new_version"] == 1

    # 越权：外人同步 create → failed FORBIDDEN
    outsider = accounts.register(prefix="sz")
    out_res = batch(
        [
            {
                "client_op_id": "c-outsider",
                "action": "create",
                "payload": {
                    "project_id": pid,
                    "object_type_id": obj_type["id"],
                    "name": "越权",
                    "geometry": POINT,
                },
            }
        ],
        hdrs=accounts.auth_headers(outsider),
    ).json()["results"][0]
    assert out_res["status"] == "failed"
    assert out_res["error"]["code"] == "FORBIDDEN"
