"""搜索模块（11.1）集成测试：权限范围、关键词、类型/bbox、自定义字段过滤与上下文。"""

from __future__ import annotations

PLOT_A = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.0]]],
}
PLOT_B = {
    "type": "Polygon",
    "coordinates": [[[120.2, 30.2], [120.3, 30.2], [120.3, 30.3], [120.2, 30.2]]],
}
REGION = {
    "type": "Polygon",
    "coordinates": [[[119.9, 29.9], [120.4, 29.9], [120.4, 30.4], [119.9, 30.4], [119.9, 29.9]]],
}
ANCHOR = {"a": 0.00001, "b": 0.0, "c": 121.4, "d": 0.0, "e": 0.00001, "f": 31.2}
LOCAL_ROOM = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [10, 0], [10, 5], [0, 5], [0, 0]]],
}
ATTRS = [
    {"key": "title", "label": "标题", "field_type": "text"},
    {"key": "stage", "label": "阶段", "field_type": "enum_single", "options": ["seed", "grow"]},
    {"key": "tags", "label": "标签字段", "field_type": "enum_multi", "options": ["a", "b", "c"]},
    {"key": "area", "label": "面积", "field_type": "number"},
    {"key": "planted", "label": "种植时间", "field_type": "datetime"},
]


def _setup_account(accounts, prefix: str, project_name: str) -> tuple[dict, dict, str]:
    account = accounts.register(prefix=prefix)
    headers = accounts.auth_headers(account)
    ws = accounts.client.get("/api/v1/workspaces", headers=headers).json()
    ws_id = next(item["id"] for item in ws["items"] if item["type"] == "personal")
    project = accounts.client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws_id, "name": project_name},
    )
    assert project.status_code == 201, project.text
    return account, headers, project.json()["id"]


def _create_type(client, headers, project_id: str, code: str = "farm_plot") -> str:
    resp = client.post(
        f"/api/v1/projects/{project_id}/object-types",
        headers=headers,
        json={
            "code": code,
            "name": code,
            "geometry_kind": "polygon",
            "attributes": ATTRS,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _create_object(client, headers, project_id: str, payload: dict) -> dict:
    resp = client.post(f"/api/v1/projects/{project_id}/objects", headers=headers, json=payload)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _names(body: dict) -> list[str]:
    return [item["name"] for item in body["items"]]


def test_search_keyword_filters_context_and_scope(accounts):
    client = accounts.client
    _owner, headers, pid = _setup_account(accounts, "se", "我的村庄")

    region_resp = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "东区", "geometry": REGION},
    )
    assert region_resp.status_code == 201, region_resp.text
    region_id = region_resp.json()["id"]
    type_id = _create_type(client, headers, pid)
    obj_a = _create_object(
        client,
        headers,
        pid,
        {
            "object_type_id": type_id,
            "name": "东区农田",
            "geometry": PLOT_A,
            "region_id": region_id,
            "tags": ["粮食", "东区"],
            "custom_attributes": {
                "title": "东区耕地",
                "stage": "seed",
                "tags": ["a", "b"],
                "area": 12.5,
                "planted": "2026-01-15T00:00:00Z",
            },
        },
    )
    obj_b = _create_object(
        client,
        headers,
        pid,
        {
            "object_type_id": type_id,
            "name": "西区果园",
            "geometry": PLOT_B,
            "tags": ["水果"],
            "custom_attributes": {
                "title": "西区果树",
                "stage": "grow",
                "tags": ["c"],
                "area": 30,
                "planted": "2026-06-01T00:00:00Z",
            },
        },
    )
    building = client.post(
        f"/api/v1/projects/{pid}/buildings", headers=headers, json={"name": "村委楼"}
    )
    assert building.status_code == 201, building.text
    floor = client.post(
        f"/api/v1/buildings/{building.json()['id']}/floors",
        headers=headers,
        json={"name": "1F", "level_index": 1, "anchor": ANCHOR},
    )
    assert floor.status_code == 201, floor.text
    space = client.post(
        f"/api/v1/floors/{floor.json()['id']}/spaces",
        headers=headers,
        json={"name": "村委会服务室", "space_type": "room", "local_geometry": LOCAL_ROOM},
    )
    assert space.status_code == 201, space.text

    # 另一个用户的私有/公共对象
    _stranger, stranger_headers, stranger_pid = _setup_account(accounts, "st", "别人项目")
    stranger_type = _create_type(client, stranger_headers, stranger_pid)
    _create_object(
        client,
        stranger_headers,
        stranger_pid,
        {
            "object_type_id": stranger_type,
            "name": "东区农田秘密",
            "geometry": PLOT_A,
        },
    )
    public_obj = _create_object(
        client,
        stranger_headers,
        stranger_pid,
        {
            "object_type_id": stranger_type,
            "name": "公共东区农田",
            "geometry": PLOT_A,
            "visibility": "public",
            "status": "published",
        },
    )

    def search(**params):
        resp = client.get("/api/v1/search", headers=headers, params=params)
        assert resp.status_code == 200, resp.text
        return resp.json()

    # 关键词（名称）与默认范围：仅自己/空间可见对象
    body = search(q="农田")
    assert _names(body) == ["东区农田"]
    assert body["total"] == 1
    item = body["items"][0]
    assert item["id"] == obj_a["id"]
    assert item["object_type"] == "farm_plot"
    assert item["context"] == {
        "project": "我的村庄",
        "region": "东区",
        "building": None,
        "floor": None,
    }
    assert item["geometry"]["type"] == "Polygon"
    assert item["score"] > 0
    assert set(body) == {"items", "page", "page_size", "total"}

    # 标签命中
    assert _names(search(q="粮食")) == ["东区农田"]
    # 关键词 + 类型
    assert _names(search(q="西区果园", type="farm_plot")) == ["西区果园"]
    assert search(q="西区果园", type="other_type")["total"] == 0

    # 分页信封
    page1 = search(type="farm_plot", page=1, page_size=1)
    page2 = search(type="farm_plot", page=2, page_size=1)
    assert page1["total"] == 2 and len(page1["items"]) == 1
    assert page2["total"] == 2 and len(page2["items"]) == 1
    assert page1["items"][0]["id"] != page2["items"][0]["id"]

    # 室内空间：上下文含建筑与楼层
    space_body = search(q="服务室", type="space")
    assert len(space_body["items"]) == 1
    space_item = space_body["items"][0]
    assert space_item["context"]["building"] == "村委楼"
    assert space_item["context"]["floor"] == "1F"
    assert space_item["context"]["project"] == "我的村庄"
    assert space_item["geometry"]["type"] == "Polygon"

    # bbox 空间过滤
    bbox_body = search(bbox="120.0,30.0,120.15,30.15")
    assert [i["id"] for i in bbox_body["items"]] == [obj_a["id"]]

    # 自定义字段过滤
    assert _names(search(attrs="stage:eq:seed")) == ["东区农田"]
    assert sorted(_names(search(attrs="stage:in:seed,grow"))) == ["东区农田", "西区果园"]
    assert _names(search(attrs="title:like:果")) == ["西区果园"]
    assert _names(search(attrs="area:gt:20")) == ["西区果园"]
    assert _names(search(attrs="area:lte:12.5")) == ["东区农田"]
    assert _names(search(attrs="area:between:10,20")) == ["东区农田"]
    assert _names(search(attrs="tags:eq:b")) == ["东区农田"]
    assert _names(search(attrs="planted:gte:2026-05-01")) == ["西区果园"]
    combined = search(attrs=["area:gte:12", "stage:eq:seed"])
    assert _names(combined) == ["东区农田"]

    # scope=public 才可见他人公共已发布对象
    assert search(q="公共")["total"] == 0
    public_body = search(q="公共", scope="public")
    assert _names(public_body) == ["公共东区农田"]
    assert public_body["items"][0]["id"] == public_obj["id"]
    # 他人私有对象不可见
    assert search(q="秘密")["total"] == 0
    # 传入对象者自己可见两个对象
    stranger_body = client.get(
        "/api/v1/search",
        headers=stranger_headers,
        params={"q": "农田"},
    ).json()
    assert sorted(_names(stranger_body)) == ["东区农田秘密", "公共东区农田"]
    assert obj_b["id"] not in [i["id"] for i in stranger_body["items"]]

    # 非法参数
    for params in (
        {"scope": "world"},
        {"attrs": "stage:regex:.*"},
        {"attrs": "nocolon"},
        {"attrs": "BadKey:eq:x"},
        {"attrs": "area:between:20,10"},
        {"attrs": "area:in:"},
        {"bbox": "1,2,3"},
        {"page_size": 101},
    ):
        bad = client.get("/api/v1/search", headers=headers, params=params)
        assert bad.status_code == 422, params
        assert bad.json()["code"] == "VALIDATION_ERROR", params


def test_search_workspace_visibility(accounts):
    client = accounts.client
    owner, owner_headers, _ = _setup_account(accounts, "sw", "团队项目")
    member = accounts.register(prefix="sm")
    member_headers = accounts.auth_headers(member)

    workspace = client.post(
        "/api/v1/workspaces", headers=owner_headers, json={"name": "团队空间"}
    )
    assert workspace.status_code == 201, workspace.text
    ws_id = workspace.json()["id"]
    added = client.post(
        f"/api/v1/workspaces/{ws_id}/members",
        headers=owner_headers,
        json={"username_or_email": member["email"], "role": "viewer"},
    )
    assert added.status_code == 201, added.text
    project = client.post(
        "/api/v1/projects",
        headers=owner_headers,
        json={"workspace_id": ws_id, "name": "团队地图"},
    )
    assert project.status_code == 201, project.text
    pid = project.json()["id"]
    type_id = _create_type(client, owner_headers, pid)
    _create_object(
        client,
        owner_headers,
        pid,
        {"object_type_id": type_id, "name": "团队共享目标", "geometry": PLOT_A},
    )

    seen = client.get(
        "/api/v1/search", headers=member_headers, params={"q": "团队共享目标"}
    )
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert _names(body) == ["团队共享目标"]
    assert body["items"][0]["context"]["project"] == "团队地图"

    mine_only = client.get(
        "/api/v1/search",
        headers=member_headers,
        params={"q": "团队共享目标", "scope": "mine"},
    )
    assert mine_only.status_code == 200
    assert mine_only.json()["total"] == 0

    # 非成员不可见
    outsider = accounts.register(prefix="so")
    outsider_body = client.get(
        "/api/v1/search",
        headers=accounts.auth_headers(outsider),
        params={"q": "团队共享目标"},
    )
    assert outsider_body.status_code == 200
    assert outsider_body.json()["total"] == 0

    # 移除成员后不可见
    removed = client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{member['id']}", headers=owner_headers
    )
    assert removed.status_code == 204, removed.text
    after = client.get(
        "/api/v1/search", headers=member_headers, params={"q": "团队共享目标"}
    )
    assert after.status_code == 200
    assert after.json()["total"] == 0
