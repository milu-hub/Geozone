"""导航模块（12.1~12.4）集成测试：室内跨层、室外路网、入口衔接、手绘路线与历史。"""

from __future__ import annotations

import pytest

# 1 本地米 = 1e-5 度（锚定仿射）；local (0,0) → (121.4, 31.2)
ANCHOR = {"a": 0.00001, "b": 0.0, "c": 121.4, "d": 0.0, "e": 0.00001, "f": 31.2}
CORRIDOR_POLY = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [10, 0], [10, 8], [0, 8], [0, 0]]],
}
ROOM_B_POLY = {
    "type": "Polygon",
    "coordinates": [[[10, 0], [20, 0], [20, 8], [10, 8], [10, 0]]],
}
ROOM_2F_POLY = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [10, 0], [10, 8], [0, 8], [0, 0]]],
}


def _setup_project(accounts, prefix: str, name: str = "导航项目"):
    account = accounts.register(prefix=prefix)
    client = accounts.client
    headers = accounts.auth_headers(account)
    ws = client.get("/api/v1/workspaces", headers=headers).json()
    ws_id = next(item["id"] for item in ws["items"] if item["type"] == "personal")
    project = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws_id, "name": name},
    )
    assert project.status_code == 201, project.text
    return account, headers, project.json()["id"]


def _create_building(client, headers, pid: str, name: str = "1 号楼") -> dict:
    resp = client.post(f"/api/v1/projects/{pid}/buildings", headers=headers, json={"name": name})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_floor(
    client, headers, building_id: str, name: str, level: int, height: float | None = None
) -> dict:
    payload: dict = {"name": name, "level_index": level, "anchor": ANCHOR}
    if height is not None:
        payload["height_m"] = height
    resp = client.post(f"/api/v1/buildings/{building_id}/floors", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_space(client, headers, floor_id: str, name: str, local_geometry: dict) -> dict:
    resp = client.post(
        f"/api/v1/floors/{floor_id}/spaces",
        headers=headers,
        json={"name": name, "space_type": "room", "local_geometry": local_geometry},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_door(
    client,
    headers,
    floor_id: str,
    point: tuple[float, float],
    *,
    name: str | None = None,
    space_a_id: str | None = None,
    space_b_id: str | None = None,
    is_entrance: bool = False,
) -> dict:
    payload: dict = {
        "local_geometry": {"type": "Point", "coordinates": [point[0], point[1]]},
        "space_a_id": space_a_id,
        "space_b_id": space_b_id,
        "is_entrance": is_entrance,
    }
    if name:
        payload["name"] = name
    resp = client.post(f"/api/v1/floors/{floor_id}/doors", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_connection(
    client, headers, floor_id: str, space_a_id: str, space_b_id: str
) -> dict:
    resp = client.post(
        f"/api/v1/floors/{floor_id}/connections",
        headers=headers,
        json={"space_a_id": space_a_id, "space_b_id": space_b_id},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _create_road_type(client, headers, pid: str) -> str:
    resp = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "road", "name": "道路", "geometry_kind": "line", "attributes": []},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _create_road(
    client,
    headers,
    pid: str,
    type_id: str,
    name: str,
    coordinates: list[list[float]],
    *,
    direction: str = "two_way",
    access_mode: str = "both",
    verified: str = "field_verified",
    node_refs: list[str] | None = None,
) -> dict:
    road: dict = {
        "road_class": "village",
        "direction": direction,
        "access_mode": access_mode,
        "verified_status": verified,
    }
    if node_refs is not None:
        road["node_refs"] = node_refs
    resp = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={
            "object_type_id": type_id,
            "name": name,
            "geometry": {"type": "LineString", "coordinates": coordinates},
            "professional": {"road": road},
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_indoor_cross_floor_route_history_and_accessible(accounts):
    client = accounts.client
    owner, headers, pid = _setup_project(accounts, "nv", "室内导航")
    building = _create_building(client, headers, pid)
    bid = building["id"]
    floor_1 = _create_floor(client, headers, bid, "1F", 1, height=4.0)
    floor_2 = _create_floor(client, headers, bid, "2F", 2, height=4.0)
    corridor = _create_space(client, headers, floor_1["id"], "走廊", CORRIDOR_POLY)
    room_b = _create_space(client, headers, floor_1["id"], "房间B", ROOM_B_POLY)
    room_2f = _create_space(client, headers, floor_2["id"], "二层房间", ROOM_2F_POLY)
    door_inner = _create_door(
        client,
        headers,
        floor_1["id"],
        (10.0, 4.0),
        name="内门",
        space_a_id=corridor["id"],
        space_b_id=room_b["id"],
    )
    _create_connection(client, headers, floor_1["id"], corridor["id"], room_b["id"])
    connector = client.post(
        f"/api/v1/buildings/{bid}/connectors",
        headers=headers,
        json={
            "name": "楼梯",
            "connector_type": "stairs",
            "floor_ids": [1, 2],
            "positions": [
                {"level_index": 1, "x": 8.0, "y": 4.0},
                {"level_index": 2, "x": 8.0, "y": 4.0},
            ],
        },
    )
    assert connector.status_code == 201, connector.text
    connector_id = connector.json()["id"]
    assert door_inner["floor_id"] == floor_1["id"]

    def plan(payload: dict, who_headers: dict | None = None):
        return client.post(
            "/api/v1/navigation/plan",
            headers=who_headers or headers,
            json=payload,
        )

    # 1) 室内跨层：走廊 → 二层房间（indoor, connector, indoor）
    body = {
        "origin": {"kind": "object", "object_id": corridor["id"]},
        "destination": {"kind": "object", "object_id": room_2f["id"]},
        "travel_mode": "foot",
        "accessible_only": False,
    }
    resp = plan(body)
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert [s["kind"] for s in result["steps"]] == ["indoor", "connector", "indoor"]
    assert result["steps"][0]["floor_id"] == floor_1["id"]
    assert result["steps"][0]["local_geometry"]["type"] == "LineString"
    assert result["steps"][1]["connector_type"] == "stairs"
    assert result["steps"][1]["from_level"] == 1
    assert result["steps"][1]["to_level"] == 2
    assert result["steps"][2]["floor_id"] == floor_2["id"]
    assert result["distance_m"] > 0
    assert result["warnings"] == []
    first_distance = result["distance_m"]

    # 2) 楼层本地坐标端点（不带 kind，自动识别）
    floor_endpoint = plan(
        {
            "origin": {"floor_id": floor_1["id"], "x": 5.0, "y": 4.0},
            "destination": {"floor_id": floor_2["id"], "x": 5.0, "y": 4.0},
        }
    )
    assert floor_endpoint.status_code == 200, floor_endpoint.text
    assert [s["kind"] for s in floor_endpoint.json()["steps"]] == [
        "indoor",
        "connector",
        "indoor",
    ]

    # 3) accessible_only：楼梯无障碍=false → 422 ROUTE_NO_ACCESSIBLE_PATH
    no_accessible = plan({**body, "accessible_only": True})
    assert no_accessible.status_code == 422
    assert no_accessible.json()["code"] == "ROUTE_NO_ACCESSIBLE_PATH"

    # 4) 打开连接器无障碍 → 可规划
    patched = client.patch(
        f"/api/v1/connectors/{connector_id}",
        headers=headers,
        json={"accessible": True, "expected_version": 1},
    )
    assert patched.status_code == 200, patched.text
    accessible = plan({**body, "accessible_only": True})
    assert accessible.status_code == 200, accessible.text
    assert [s["kind"] for s in accessible.json()["steps"]] == ["indoor", "connector", "indoor"]

    # 5) 越权：他人对象不可作为端点
    stranger = accounts.register(prefix="ns")
    stranger_headers = accounts.auth_headers(stranger)
    forbidden = plan(body, who_headers=stranger_headers)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"

    # 6) 历史记录：三次成功规划各一条；含请求快照与结果摘要
    history = client.get("/api/v1/navigation/history", headers=headers)
    assert history.status_code == 200, history.text
    hist = history.json()
    assert hist["total"] == 3
    assert {"items", "page", "page_size", "total"} <= set(hist)
    latest = hist["items"][0]
    assert latest["result_summary"]["distance_m"] == first_distance
    assert latest["request"]["origin"]["kind"] == "object"
    assert latest["request"]["travel_mode"] == "foot"
    assert latest["created_at"]

    # 他人不可删除我的历史；本人删除成功
    first_history_id = hist["items"][-1]["id"]
    other_delete = client.delete(
        f"/api/v1/navigation/history/{first_history_id}", headers=stranger_headers
    )
    assert other_delete.status_code == 403
    assert other_delete.json()["code"] == "FORBIDDEN"
    own_delete = client.delete(
        f"/api/v1/navigation/history/{first_history_id}", headers=headers
    )
    assert own_delete.status_code == 204
    assert client.delete(
        f"/api/v1/navigation/history/{first_history_id}", headers=headers
    ).status_code == 404
    assert client.get("/api/v1/navigation/history", headers=headers).json()["total"] == 2
    assert client.get("/api/v1/navigation/history", headers=stranger_headers).json()["total"] == 0

    # 7) 关闭连接器后无路可达 → 404 ROUTE_NOT_FOUND
    closed = client.patch(
        f"/api/v1/connectors/{connector_id}",
        headers=headers,
        json={"is_open": False, "expected_version": 2},
    )
    assert closed.status_code == 200, closed.text
    not_found = plan(body)
    assert not_found.status_code == 404
    assert not_found.json()["code"] == "ROUTE_NOT_FOUND"

    # 8) 非法请求体
    for bad in (
        {"origin": {"kind": "object"}, "destination": {"kind": "coord", "lat": 31, "lng": 121}},
        {
            "origin": {"kind": "coord", "lat": 91, "lng": 121},
            "destination": {"floor_id": floor_1["id"], "x": 1},
        },
        {
            "origin": {"kind": "coord", "lat": 31, "lng": 121},
            "destination": {"floor_id": floor_1["id"], "x": 1, "y": 2},
            "travel_mode": "swim",
        },
    ):
        resp_bad = plan(bad)
        assert resp_bad.status_code == 422, bad
        assert resp_bad.json()["code"] == "VALIDATION_ERROR"


def test_outdoor_routing_direction_modes_and_warnings(accounts):
    client = accounts.client
    _owner, headers, pid = _setup_project(accounts, "no", "室外导航")
    type_id = _create_road_type(client, headers, pid)
    _create_road(
        client, headers, pid, type_id, "主干道", [[121.5, 31.0], [121.502, 31.0]]
    )
    _create_road(
        client,
        headers,
        pid,
        type_id,
        "未核实路",
        [[121.51, 31.0], [121.511, 31.0]],
        verified="unverified",
    )
    _create_road(
        client,
        headers,
        pid,
        type_id,
        "单行道",
        [[121.52, 31.0], [121.521, 31.0]],
        direction="one_way_forward",
        access_mode="foot",
        verified="platform_verified",
    )
    _create_road(
        client,
        headers,
        pid,
        type_id,
        "车行道",
        [[121.53, 31.0], [121.531, 31.0]],
        access_mode="vehicle",
        verified="field_verified",
    )
    # node_refs 拓扑：两条端点不重合的道路通过共享引用连通
    _create_road(
        client,
        headers,
        pid,
        type_id,
        "引用路1",
        [[121.54, 31.0], [121.5405, 31.0]],
        node_refs=["n1", "n2"],
        verified="field_verified",
    )
    _create_road(
        client,
        headers,
        pid,
        type_id,
        "引用路2",
        [[121.571, 31.0], [121.5715, 31.0]],
        node_refs=["n2", "n3"],
        verified="field_verified",
    )

    def plan(origin: dict, destination: dict, **extra):
        return client.post(
            "/api/v1/navigation/plan",
            headers=headers,
            json={"origin": origin, "destination": destination, **extra},
        )

    coord = lambda lng, lat=31.0: {"kind": "coord", "lng": lng, "lat": lat}  # noqa: E731

    # 主干道双向：正向/反向均可，未核实道路触发告警
    forward = plan(coord(121.5), coord(121.502))
    assert forward.status_code == 200, forward.text
    forward_body = forward.json()
    assert len(forward_body["steps"]) == 1
    assert forward_body["steps"][0]["kind"] == "outdoor"
    assert forward_body["steps"][0]["geometry"]["type"] == "LineString"
    assert 180 < forward_body["distance_m"] < 200
    assert "部分道路未经核实" in forward_body["warnings"]
    backward = plan(coord(121.502), coord(121.5))
    assert backward.status_code == 200
    assert 180 < backward.json()["distance_m"] < 200

    # 单行道方向
    assert plan(coord(121.52), coord(121.521)).status_code == 200
    reverse = plan(coord(121.521), coord(121.52))
    assert reverse.status_code == 404
    assert reverse.json()["code"] == "ROUTE_NOT_FOUND"

    # travel_mode 过滤 access_mode
    assert plan(coord(121.53), coord(121.531), travel_mode="vehicle").status_code == 200
    foot_only = plan(coord(121.53), coord(121.531), travel_mode="foot")
    assert foot_only.status_code == 404
    vehicle_stairs = plan(coord(121.52), coord(121.521), travel_mode="vehicle")
    assert vehicle_stairs.status_code == 404

    # node_refs 引用拓扑连通（端点坐标不重合）
    via_refs = plan(coord(121.54), coord(121.5715))
    assert via_refs.status_code == 200, via_refs.text
    assert 80 < via_refs.json()["distance_m"] < 110

    # 远离路网的点不可达
    far = plan(coord(121.6), coord(121.601))
    assert far.status_code == 404
    assert far.json()["code"] == "ROUTE_NOT_FOUND"


def test_entrance_to_indoor_continuous_and_routes_crud(accounts):
    client = accounts.client
    _owner, headers, pid = _setup_project(accounts, "nc", "连续导航")
    type_id = _create_road_type(client, headers, pid)
    _create_road(
        client,
        headers,
        pid,
        type_id,
        "楼前道路",
        [[121.399, 31.20015], [121.403, 31.20015]],
        verified="platform_verified",
    )
    building = _create_building(client, headers, pid)
    bid = building["id"]
    floor = _create_floor(client, headers, bid, "1F", 1, height=4.0)
    corridor = _create_space(client, headers, floor["id"], "走廊", CORRIDOR_POLY)
    room_b = _create_space(client, headers, floor["id"], "房间B", ROOM_B_POLY)
    entrance = _create_door(
        client,
        headers,
        floor["id"],
        (5.0, 9.0),
        name="入口",
        space_a_id=corridor["id"],
        is_entrance=True,
    )
    assert entrance["professional"]["door"]["is_entrance"] is True
    _create_connection(client, headers, floor["id"], corridor["id"], room_b["id"])

    def plan(payload: dict):
        return client.post("/api/v1/navigation/plan", headers=headers, json=payload)

    # 室外坐标 → 室内空间：室外段吸附道路 + 入口门厅衔接 + 室内段
    out_to_in = plan(
        {
            "origin": {"kind": "coord", "lng": 121.402, "lat": 31.20015},
            "destination": {"kind": "object", "object_id": room_b["id"]},
        }
    )
    assert out_to_in.status_code == 200, out_to_in.text
    body = out_to_in.json()
    assert [step["kind"] for step in body["steps"]] == ["outdoor", "indoor"]
    assert body["steps"][0]["geometry"]["type"] == "LineString"
    assert body["steps"][1]["floor_id"] == floor["id"]
    indoor_coords = body["steps"][1]["local_geometry"]["coordinates"]
    assert indoor_coords[0] == pytest.approx([5.0, 9.0], abs=1e-6)
    assert indoor_coords[-1] == pytest.approx([15.0, 4.0], abs=1e-6)
    assert body["distance_m"] > 150

    # 反向：室内空间 → 室外坐标
    in_to_out = plan(
        {
            "origin": {"kind": "object", "object_id": room_b["id"]},
            "destination": {"kind": "coord", "lng": 121.399, "lat": 31.20015},
        }
    )
    assert in_to_out.status_code == 200, in_to_out.text
    assert [step["kind"] for step in in_to_out.json()["steps"]] == ["indoor", "outdoor"]

    # 楼层本地坐标端点
    floor_pos = plan(
        {
            "origin": {"kind": "coord", "lng": 121.399, "lat": 31.20015},
            "destination": {"floor_id": floor["id"], "x": 15.0, "y": 4.0},
        }
    )
    assert floor_pos.status_code == 200, floor_pos.text
    assert [step["kind"] for step in floor_pos.json()["steps"]] == ["outdoor", "indoor"]

    # 12.2 手绘路线 CRUD
    points = [
        {"lat": 31.2, "lng": 121.4},
        {"lat": 31.201, "lng": 121.401, "floor_id": floor["id"]},
    ]
    created = client.post(
        f"/api/v1/projects/{pid}/routes",
        headers=headers,
        json={"name": "晨练路线", "travel_mode": "foot", "points": points},
    )
    assert created.status_code == 201, created.text
    route = created.json()
    route_id = route["id"]
    assert route["name"] == "晨练路线"
    assert route["project_id"] == pid
    assert route["is_navigable"] is False
    assert route["travel_mode"] == "foot"
    assert route["points"][1]["floor_id"] == floor["id"]

    listed = client.get(f"/api/v1/projects/{pid}/routes", headers=headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [route_id]

    patched = client.patch(
        f"/api/v1/routes/{route_id}",
        headers=headers,
        json={
            "name": "傍晚路线",
            "travel_mode": "vehicle",
            "is_navigable": True,
            "points": [{"lat": 31.3, "lng": 121.5}, {"lat": 31.31, "lng": 121.51}],
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "傍晚路线"
    assert patched.json()["travel_mode"] == "vehicle"
    assert patched.json()["is_navigable"] is False
    assert len(patched.json()["points"]) == 2

    # 非法路线：点数不足 / 楼层不属于项目 / 坐标越界
    one_point = client.post(
        f"/api/v1/projects/{pid}/routes",
        headers=headers,
        json={"name": "坏路线", "points": [{"lat": 31.2, "lng": 121.4}]},
    )
    assert one_point.status_code == 422
    assert one_point.json()["code"] == "VALIDATION_ERROR"
    bad_floor = client.post(
        f"/api/v1/projects/{pid}/routes",
        headers=headers,
        json={
            "name": "坏楼层",
            "points": [
                {"lat": 31.2, "lng": 121.4},
                {"lat": 31.21, "lng": 121.41, "floor_id": "00000000-0000-7000-8000-000000000000"},
            ],
        },
    )
    assert bad_floor.status_code == 422
    assert bad_floor.json()["code"] == "VALIDATION_ERROR"
    bad_lat = client.post(
        f"/api/v1/projects/{pid}/routes",
        headers=headers,
        json={"name": "坏坐标", "points": [{"lat": 95, "lng": 121.4}, {"lat": 31, "lng": 121.4}]},
    )
    assert bad_lat.status_code == 422

    # 权限：他人不可读写项目路线
    stranger = accounts.register(prefix="nd")
    stranger_headers = accounts.auth_headers(stranger)
    assert client.get(f"/api/v1/projects/{pid}/routes", headers=stranger_headers).status_code == 403
    assert (
        client.post(
            f"/api/v1/projects/{pid}/routes",
            headers=stranger_headers,
            json={"name": "越权", "points": points},
        ).status_code
        == 403
    )
    assert (
        client.patch(
            f"/api/v1/routes/{route_id}", headers=stranger_headers, json={"name": "越权"}
        ).status_code
        == 403
    )
    assert (
        client.delete(f"/api/v1/routes/{route_id}", headers=stranger_headers).status_code == 403
    )

    # 删除（软删）后列表不再返回，再操作 404
    deleted = client.delete(f"/api/v1/routes/{route_id}", headers=headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/projects/{pid}/routes", headers=headers).json() == []
    assert client.delete(f"/api/v1/routes/{route_id}", headers=headers).status_code == 404
    assert (
        client.patch(
            f"/api/v1/routes/{route_id}", headers=headers, json={"name": "已删除"}
        ).status_code
        == 404
    )
