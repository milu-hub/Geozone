"""缓存与失效链路集成测试（详细设计 6.2 / 7.2）：对象详情、项目分块、权限、导航图。"""

from __future__ import annotations

import json

from app.core.redis import get_redis_client, nav_graph_key, object_cache_key
from app.services.cache_invalidation import (
    workspace_chunk_prefix,
    workspace_permission_prefix,
)

PLOT = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.0]]],
}
ANCHOR = {"a": 0.00001, "b": 0.0, "c": 121.4, "d": 0.0, "e": 0.00001, "f": 31.2}
ROOM_POLY = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [10, 0], [10, 8], [0, 8], [0, 0]]],
}


def _setup_project(accounts, prefix: str = "cv"):
    account = accounts.register(prefix=prefix)
    client = accounts.client
    headers = accounts.auth_headers(account)
    ws_resp = client.get("/api/v1/workspaces", headers=headers)
    assert ws_resp.status_code == 200, ws_resp.text
    ws = next(i for i in ws_resp.json()["items"] if i["type"] == "personal")
    project = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws["id"], "name": "缓存项目"},
    )
    assert project.status_code == 201, project.text
    pid = project.json()["id"]
    obj_type = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "poi", "name": "地点", "geometry_kind": "polygon", "attributes": []},
    )
    assert obj_type.status_code == 201, obj_type.text
    return account, headers, ws["id"], pid, obj_type.json()["id"]


def _scan_keys(pattern: str) -> list[str]:
    return [str(key) for key in get_redis_client().scan_iter(match=pattern, count=200)]


def test_object_detail_and_chunk_cache_invalidation(accounts):
    client = accounts.client
    account, headers, workspace_id, pid, type_id = _setup_project(accounts, "co")
    created = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={"object_type_id": type_id, "name": "原始对象", "geometry": PLOT},
    )
    assert created.status_code == 201, created.text
    oid = created.json()["id"]

    # 私有对象详情缓存写入 obj:u:{uid}:{oid}
    first = client.get(f"/api/v1/objects/{oid}", headers=headers)
    assert first.status_code == 200
    assert first.json()["name"] == "原始对象"
    detail_key = object_cache_key(account["id"], oid)
    assert get_redis_client().get(detail_key) is not None
    # 命中缓存：改写缓存内容后读取仍返回缓存值，验证确实走缓存而非回源
    cached_payload = first.json()
    cached_payload["name"] = "缓存命中名称"
    get_redis_client().set(detail_key, json.dumps(cached_payload), ex=60)
    hit = client.get(f"/api/v1/objects/{oid}", headers=headers)
    assert hit.status_code == 200
    assert hit.json()["name"] == "缓存命中名称"

    # 项目分块查询缓存写入 obj:g:{ws}:bbox:{hash}
    chunk_prefix = workspace_chunk_prefix(workspace_id)
    listed = client.get(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        params={"bbox": "119.9,29.9,120.4,30.4"},
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert _scan_keys(f"{chunk_prefix}*"), "项目分块缓存未写入"

    # 更新对象：详情缓存与项目分块缓存同时失效
    patched = client.patch(
        f"/api/v1/objects/{oid}",
        headers=headers,
        json={"name": "缓存更新", "expected_version": 1},
    )
    assert patched.status_code == 200, patched.text
    assert get_redis_client().get(detail_key) is None
    assert _scan_keys(f"{chunk_prefix}*") == []

    # 重新读取写回缓存且内容为新值；分块重新查询包含新名称
    refreshed = client.get(f"/api/v1/objects/{oid}", headers=headers)
    assert refreshed.status_code == 200
    assert refreshed.json()["name"] == "缓存更新"
    assert get_redis_client().get(detail_key) is not None
    chunk_again = client.get(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        params={"bbox": "119.9,29.9,120.4,30.4"},
    )
    assert chunk_again.json()["items"][0]["name"] == "缓存更新"

    # 新建第二个对象：项目分块缓存失效（下次查询 total=2）
    second = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={"object_type_id": type_id, "name": "第二个对象", "geometry": PLOT},
    )
    assert second.status_code == 201, second.text
    assert _scan_keys(f"{chunk_prefix}*") == []
    listed2 = client.get(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        params={"bbox": "119.9,29.9,120.4,30.4"},
    )
    assert listed2.json()["total"] == 2

    # 删除对象：详情缓存失效且对象不可再读
    assert get_redis_client().get(detail_key) is not None
    deleted = client.delete(f"/api/v1/objects/{oid}", headers=headers)
    assert deleted.status_code == 204
    assert get_redis_client().get(detail_key) is None
    assert client.get(f"/api/v1/objects/{oid}", headers=headers).status_code == 404


def test_permission_cache_invalidated_on_acl_and_member_changes(accounts):
    client = accounts.client
    owner, owner_headers, workspace_id, pid, _type_id = _setup_project(accounts, "cp")
    user = accounts.register(prefix="cq")
    user_headers = accounts.auth_headers(user)
    perm_prefix = workspace_permission_prefix(workspace_id)

    # 未授权访问：缓存 none 结果
    assert client.get(f"/api/v1/projects/{pid}", headers=user_headers).status_code == 403
    assert _scan_keys(f"{perm_prefix}*"), "权限结果未写入缓存"

    # 授权 view：ACL 写后按工作空间前缀失效，随后立即生效
    granted = client.post(
        f"/api/v1/resources/project/{pid}/permissions",
        headers=owner_headers,
        json={"grantee_type": "user", "grantee_id": user["id"], "level": "view"},
    )
    assert granted.status_code == 201, granted.text
    assert _scan_keys(f"{perm_prefix}*") == []
    allowed = client.get(f"/api/v1/projects/{pid}", headers=user_headers)
    assert allowed.status_code == 200
    assert allowed.json()["role"] == "viewer"
    assert _scan_keys(f"{perm_prefix}*")

    # 撤销 view：缓存失效后立即回收访问
    revoked = client.delete(
        f"/api/v1/permissions/{granted.json()['id']}", headers=owner_headers
    )
    assert revoked.status_code == 204
    assert _scan_keys(f"{perm_prefix}*") == []
    assert client.get(f"/api/v1/projects/{pid}", headers=user_headers).status_code == 403

    # 团队空间成员变更：add/update/remove 均触发工作空间权限缓存失效
    team = client.post("/api/v1/workspaces", headers=owner_headers, json={"name": "缓存团队"})
    assert team.status_code == 201, team.text
    team_id = team.json()["id"]
    team_project = client.post(
        "/api/v1/projects",
        headers=owner_headers,
        json={"workspace_id": team_id, "name": "团队项目"},
    )
    assert team_project.status_code == 201, team_project.text
    team_pid = team_project.json()["id"]
    team_prefix = workspace_permission_prefix(team_id)

    assert client.get(f"/api/v1/projects/{team_pid}", headers=user_headers).status_code == 403
    added = client.post(
        f"/api/v1/workspaces/{team_id}/members",
        headers=owner_headers,
        json={"username_or_email": user["email"], "role": "viewer"},
    )
    assert added.status_code == 201, added.text
    assert _scan_keys(f"{team_prefix}*") == []
    assert client.get(f"/api/v1/projects/{team_pid}", headers=user_headers).json()["role"] == "viewer"

    updated = client.patch(
        f"/api/v1/workspaces/{team_id}/members/{user['id']}",
        headers=owner_headers,
        json={"role": "editor"},
    )
    assert updated.status_code == 200, updated.text
    assert _scan_keys(f"{team_prefix}*") == []
    assert client.get(f"/api/v1/projects/{team_pid}", headers=user_headers).json()["role"] == "editor"

    removed = client.delete(
        f"/api/v1/workspaces/{team_id}/members/{user['id']}", headers=owner_headers
    )
    assert removed.status_code == 204
    assert _scan_keys(f"{team_prefix}*") == []
    assert client.get(f"/api/v1/projects/{team_pid}", headers=user_headers).status_code == 403


def test_navigation_cache_invalidation(accounts):
    client = accounts.client
    _owner, headers, _workspace_id, pid, _type_id = _setup_project(accounts, "cn")
    building = client.post(
        f"/api/v1/projects/{pid}/buildings",
        headers=headers,
        json={"name": "导航缓存楼"},
    )
    assert building.status_code == 201, building.text
    building_id = building.json()["building_id"]
    floor = client.post(
        f"/api/v1/buildings/{building_id}/floors",
        headers=headers,
        json={"name": "一层", "level_index": 0, "anchor": ANCHOR},
    )
    assert floor.status_code == 201, floor.text
    floor_id = floor.json()["id"]

    nav_key = nav_graph_key(building_id)
    plan_body = {
        "origin": {"floor_id": floor_id, "x": 1.0, "y": 1.0},
        "destination": {"floor_id": floor_id, "x": 8.0, "y": 6.0},
    }
    # 无室内边时规划 404，但已装载并缓存该建筑的室内导航数据
    resp = client.post("/api/v1/navigation/plan", headers=headers, json=plan_body)
    assert resp.status_code in (200, 404)
    assert get_redis_client().get(nav_key) is not None, "导航图缓存未写入"

    # 楼层更新：失效 nav 缓存
    patched_floor = client.patch(
        f"/api/v1/floors/{floor_id}",
        headers=headers,
        json={"name": "首层", "expected_version": 1},
    )
    assert patched_floor.status_code == 200, patched_floor.text
    assert get_redis_client().get(nav_key) is None

    # 再次规划写入缓存；创建室内空间（对象写）同样失效该建筑 nav 缓存
    client.post("/api/v1/navigation/plan", headers=headers, json=plan_body)
    assert get_redis_client().get(nav_key) is not None
    space = client.post(
        f"/api/v1/floors/{floor_id}/spaces",
        headers=headers,
        json={"name": "房间", "space_type": "room", "local_geometry": ROOM_POLY},
    )
    assert space.status_code == 201, space.text
    assert get_redis_client().get(nav_key) is None
