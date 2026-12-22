"""收藏模块（13）集成测试：幂等创建、分页与摘要、权限、目标删除后的摘要降级。"""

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


def _setup(accounts):
    owner = accounts.register(prefix="fa")
    client = accounts.client
    headers = accounts.auth_headers(owner)
    ws = client.get("/api/v1/workspaces", headers=headers).json()
    ws_id = next(item["id"] for item in ws["items"] if item["type"] == "personal")
    project = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws_id, "name": "收藏项目"},
    )
    assert project.status_code == 201, project.text
    pid = project.json()["id"]
    obj_type = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "poi", "name": "地点", "geometry_kind": "polygon", "attributes": []},
    )
    assert obj_type.status_code == 201, obj_type.text
    type_id = obj_type.json()["id"]

    def create_object(name: str) -> dict:
        resp = client.post(
            f"/api/v1/projects/{pid}/objects",
            headers=headers,
            json={"object_type_id": type_id, "name": name, "geometry": PLOT},
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    obj = create_object("茶室")
    region = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "东区", "geometry": REGION},
    )
    assert region.status_code == 201, region.text
    route = client.post(
        f"/api/v1/projects/{pid}/routes",
        headers=headers,
        json={
            "name": "散步路线",
            "travel_mode": "foot",
            "points": [{"lat": 31.2, "lng": 121.4}, {"lat": 31.21, "lng": 121.41}],
        },
    )
    assert route.status_code == 201, route.text
    return owner, headers, pid, type_id, obj, region.json(), route.json(), create_object


def test_favorites_flow(accounts):
    client = accounts.client
    _owner, headers, pid, type_id, obj, region, route, create_object = _setup(accounts)
    obj_id = obj["id"]
    region_id = region["id"]
    route_id = route["id"]

    def add_favorite(target_type: str, target_id: str):
        return client.post(
            "/api/v1/favorites",
            headers=headers,
            json={"target_type": target_type, "target_id": target_id},
        )

    # 创建：201；重复收藏幂等：200 且返回同一条
    created_obj = add_favorite("object", obj_id)
    assert created_obj.status_code == 201, created_obj.text
    first = created_obj.json()
    assert first["target_type"] == "object"
    assert first["target_id"] == obj_id
    assert first["summary"]["name"] == "茶室"
    assert first["summary"]["project_id"] == pid
    assert first["summary"]["floor_id"] is None
    duplicate = add_favorite("object", obj_id)
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["created_at"] == first["created_at"]

    created_route = add_favorite("route", route_id)
    assert created_route.status_code == 201, created_route.text
    assert created_route.json()["summary"] == {
        "id": route_id,
        "name": "散步路线",
        "travel_mode": "foot",
        "project_id": pid,
    }
    created_region = add_favorite("region", region_id)
    assert created_region.status_code == 201, created_region.text
    assert created_region.json()["summary"]["name"] == "东区"

    # 列表：全部 + 类型过滤 + 分页信封（体积与目标摘要）
    listed = client.get("/api/v1/favorites", headers=headers)
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 3
    assert set(body) == {"items", "page", "page_size", "total"}
    assert {item["target_type"] for item in body["items"]} == {"object", "route", "region"}
    assert all(item["summary"] is not None for item in body["items"])

    only_objects = client.get(
        "/api/v1/favorites", headers=headers, params={"target_type": "object"}
    ).json()
    assert only_objects["total"] == 1
    assert only_objects["items"][0]["target_id"] == obj_id

    page_one = client.get(
        "/api/v1/favorites", headers=headers, params={"page": 1, "page_size": 2}
    ).json()
    page_two = client.get(
        "/api/v1/favorites", headers=headers, params={"page": 2, "page_size": 2}
    ).json()
    assert page_one["total"] == 3 and len(page_one["items"]) == 2
    assert page_two["total"] == 3 and len(page_two["items"]) == 1

    # 非法参数 / 不存在目标
    bad_type = client.post(
        "/api/v1/favorites",
        headers=headers,
        json={"target_type": "bad", "target_id": obj_id},
    )
    assert bad_type.status_code == 422
    assert bad_type.json()["code"] == "VALIDATION_ERROR"
    bad_query = client.get("/api/v1/favorites", headers=headers, params={"target_type": "bad"})
    assert bad_query.status_code == 422
    missing = add_favorite("object", str(uuid.uuid4()))
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    # 越权：他人不能收藏私有对象，也看不到我的收藏
    stranger = accounts.register(prefix="fs")
    stranger_headers = accounts.auth_headers(stranger)
    forbidden = client.post(
        "/api/v1/favorites",
        headers=stranger_headers,
        json={"target_type": "object", "target_id": obj_id},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"
    assert (
        client.get("/api/v1/favorites", headers=stranger_headers).json()["total"] == 0
    )
    # 他人删除同名目标仅影响自己的收藏（当前无收藏，幂等 204），不影响我的收藏
    other_delete = client.delete(
        f"/api/v1/favorites/object/{obj_id}", headers=stranger_headers
    )
    assert other_delete.status_code == 204
    assert client.get("/api/v1/favorites", headers=headers).json()["total"] == 3

    # 取消收藏：204 幂等
    removed = client.delete(f"/api/v1/favorites/object/{obj_id}", headers=headers)
    assert removed.status_code == 204
    assert client.delete(f"/api/v1/favorites/object/{obj_id}", headers=headers).status_code == 204
    assert client.get("/api/v1/favorites", headers=headers).json()["total"] == 2
    # 非法路径 target_type
    bad_delete = client.delete(f"/api/v1/favorites/bogus/{obj_id}", headers=headers)
    assert bad_delete.status_code == 422

    # 目标被删除后收藏仍在列表，但摘要为 null
    other_obj = create_object("待删除地点")
    assert add_favorite("object", other_obj["id"]).status_code == 201
    deleted_obj = client.delete(f"/api/v1/objects/{other_obj['id']}", headers=headers)
    assert deleted_obj.status_code == 204
    degraded = client.get(
        "/api/v1/favorites", headers=headers, params={"target_type": "object"}
    ).json()
    assert degraded["total"] == 1
    assert degraded["items"][0]["target_id"] == other_obj["id"]
    assert degraded["items"][0]["summary"] is None
