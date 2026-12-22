"""数据导入导出（15.1~15.3）集成测试：导出产物、区域过滤、GPX 边界、任务状态与导入闭环。"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import uuid

import pytest

ANCHOR = {"a": 1e-5, "b": 0.0, "c": 121.4, "d": 0.0, "e": 1e-5, "f": 31.2}
FARM_IN = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.0]]],
}
FARM_OUT = {
    "type": "Polygon",
    "coordinates": [[[120.5, 30.5], [120.6, 30.5], [120.6, 30.6], [120.5, 30.5]]],
}
REGION = {
    "type": "Polygon",
    "coordinates": [[[119.9, 29.9], [120.2, 29.9], [120.2, 30.2], [119.9, 30.2], [119.9, 29.9]]],
}
BUILDING_POLY = {
    "type": "Polygon",
    "coordinates": [[[121.4, 31.2], [121.42, 31.2], [121.42, 31.22], [121.4, 31.2]]],
}
SPACE_POLY = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [10, 0], [10, 8], [0, 8], [0, 0]]],
}
FARM_ATTRS = [
    {"key": "title", "label": "标题", "field_type": "text"},
    {"key": "cover", "label": "封面", "field_type": "image"},
]


def _require_storage() -> None:
    try:
        from app.core.config import get_settings
        from app.core.storage import get_storage_client

        settings = get_settings()
        if not get_storage_client().bucket_exists(settings.s3_bucket):
            pytest.skip("对象存储桶未就绪（需 docker compose up storage）")
    except Exception:  # noqa: BLE001
        pytest.skip("对象存储不可用（需 docker compose up storage）")


def _setup(accounts, prefix: str, name: str):
    account = accounts.register(prefix=prefix)
    headers = accounts.auth_headers(account)
    client = accounts.client
    ws = client.get("/api/v1/workspaces", headers=headers).json()
    ws_id = next(item["id"] for item in ws["items"] if item["type"] == "personal")
    project = client.post(
        "/api/v1/projects", headers=headers, json={"workspace_id": ws_id, "name": name}
    )
    assert project.status_code == 201, project.text
    return account, headers, ws_id, project.json()["id"]


def _http_put(url: str, data: bytes, content_type: str) -> int:
    request = urllib.request.Request(url, data=data, method="PUT")
    request.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


def _download(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=20) as response:
        return response.read()


def _upload_file(client, headers, filename: str, mime: str, data: bytes) -> str:
    presign = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "file", "filename": filename, "mime": mime, "size_bytes": len(data)},
    )
    assert presign.status_code == 201, presign.text
    body = presign.json()
    assert _http_put(body["upload_url"], data, mime) == 200
    confirm = client.post(
        f"/api/v1/attachments/{body['attachment_id']}/confirm", headers=headers
    )
    assert confirm.status_code == 200, confirm.text
    return body["attachment_id"]


def _wait_task(client, headers, task_id: str, who: dict | None = None) -> dict:
    response = None
    for _ in range(100):
        response = client.get(f"/api/v1/tasks/{task_id}", headers=who or headers)
        assert response.status_code == 200, response.text
        body = response.json()
        if body["status"] in ("done", "failed"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"任务未完成: {response.json() if response else None}")


def _create_type(client, headers, pid: str, code: str = "farm_plot") -> str:
    resp = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": code,
            "name": "农田地块",
            "geometry_kind": "polygon",
            "attributes": FARM_ATTRS,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _create_farm(client, headers, pid: str, type_id: str, payload: dict) -> dict:
    resp = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={"object_type_id": type_id, **payload},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _setup_indoor(client, headers, pid: str) -> dict:
    """创建建筑 + 两层 + 两个空间 + 门 + 连接器，返回各实体 ID。"""
    building = client.post(
        f"/api/v1/projects/{pid}/buildings",
        headers=headers,
        json={
            "name": "1 号楼",
            "geometry": BUILDING_POLY,
            "building_type": "mall",
            "address": "测试路 1 号",
        },
    )
    assert building.status_code == 201, building.text
    building_id = building.json()["id"]
    floor_1 = client.post(
        f"/api/v1/buildings/{building_id}/floors",
        headers=headers,
        json={"name": "1F", "level_index": 1, "anchor": ANCHOR, "height_m": 4.0},
    )
    assert floor_1.status_code == 201, floor_1.text
    floor_2 = client.post(
        f"/api/v1/buildings/{building_id}/floors",
        headers=headers,
        json={"name": "2F", "level_index": 2, "anchor": ANCHOR, "height_m": 4.0},
    )
    assert floor_2.status_code == 201, floor_2.text
    space_1 = client.post(
        f"/api/v1/floors/{floor_1.json()['id']}/spaces",
        headers=headers,
        json={"name": "走廊", "space_type": "corridor", "local_geometry": SPACE_POLY},
    )
    assert space_1.status_code == 201, space_1.text
    space_2 = client.post(
        f"/api/v1/floors/{floor_2.json()['id']}/spaces",
        headers=headers,
        json={"name": "二层房间", "space_type": "room", "local_geometry": SPACE_POLY},
    )
    assert space_2.status_code == 201, space_2.text
    door = client.post(
        f"/api/v1/floors/{floor_1.json()['id']}/doors",
        headers=headers,
        json={
            "name": "入口",
            "local_geometry": {"type": "Point", "coordinates": [5.0, 4.0]},
            "space_a_id": space_1.json()["id"],
            "is_entrance": True,
        },
    )
    assert door.status_code == 201, door.text
    connector = client.post(
        f"/api/v1/buildings/{building_id}/connectors",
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
    return {
        "building_id": building_id,
        "floor_1_id": floor_1.json()["id"],
        "floor_2_id": floor_2.json()["id"],
        "space_1_id": space_1.json()["id"],
        "space_2_id": space_2.json()["id"],
        "door_id": door.json()["id"],
        "connector_id": connector.json()["id"],
    }


def test_export_geojson_gpx_and_region_filter(accounts):
    _require_storage()
    client = accounts.client
    _owner, headers, _ws_id, pid = _setup(accounts, "ex", "导出项目")

    region = client.post(
        f"/api/v1/projects/{pid}/regions",
        headers=headers,
        json={"name": "东区", "geometry": REGION},
    )
    assert region.status_code == 201, region.text
    region_id = region.json()["id"]
    type_id = _create_type(client, headers, pid)

    cover = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "image", "filename": "cover.png", "mime": "image/png", "size_bytes": 10},
    )
    assert cover.status_code == 201, cover.text
    cover_id = cover.json()["attachment_id"]

    farm_in = _create_farm(
        client,
        headers,
        pid,
        type_id,
        {
            "name": "东区农田",
            "geometry": FARM_IN,
            "region_id": region_id,
            "tags": ["粮食"],
            "custom_attributes": {"title": "东区农田", "cover": cover_id},
        },
    )
    _create_farm(
        client,
        headers,
        pid,
        type_id,
        {"name": "西区果园", "geometry": FARM_OUT, "custom_attributes": {"title": "西区"}},
    )
    _setup_indoor(client, headers, pid)

    # 15.1 默认导出（geojson，include 省略=全选三类）
    started = client.post(f"/api/v1/projects/{pid}/exports", headers=headers, json={})
    assert started.status_code == 202, started.text
    task = _wait_task(client, headers, started.json()["task_id"])
    assert task["kind"] == "export"
    assert task["status"] == "done"
    assert task["progress"] == 100
    assert task["error"] is None
    result = task["result"]
    assert result["format"] == "geojson"
    assert result["expires_in"] == 600
    assert "download_url" in result and "X-Amz-Signature=" in result["download_url"]
    assert result["objects"] == 7
    assert result["floors"] == 2
    assert result["connectors"] == 1
    assert result["attachments"] == 1
    assert "object_key" not in result

    doc = json.loads(_download(result["download_url"]).decode("utf-8"))
    assert doc["type"] == "FeatureCollection"
    assert doc["geozone_export"] == "1.0"
    assert doc["metadata"]["project_id"] == pid
    assert doc["metadata"]["project_name"] == "导出项目"
    assert doc["metadata"]["include"] == ["objects", "floors", "connectors"]
    assert doc["metadata"]["counts"]["objects"] == 7
    assert len(doc["features"]) == 7
    type_codes = {item["code"] for item in doc["object_types"]}
    assert {"farm_plot", "building", "space", "door", "connector"} <= type_codes
    assert len(doc["floors"]) == 2
    assert len(doc["connectors"]) == 1
    assert doc["layers"] == []
    assert len(doc["attachments"]) == 1
    assert doc["attachments"][0]["id"] == cover_id
    assert doc["attachments"][0]["filename"] == "cover.png"

    features_by_name = {item["properties"]["name"]: item for item in doc["features"]}
    farm_feature = features_by_name["东区农田"]
    assert farm_feature["id"] == farm_in["id"]
    assert farm_feature["geometry"]["type"] == "Polygon"
    assert farm_feature["properties"]["object_type"] == "farm_plot"
    assert farm_feature["properties"]["region_id"] == region_id
    assert farm_feature["properties"]["tags"] == ["粮食"]
    assert farm_feature["properties"]["custom_attributes"]["cover"] == cover_id
    assert farm_feature["properties"]["local_geometry"] is None
    space_feature = features_by_name["走廊"]
    assert space_feature["properties"]["floor_id"] is not None
    assert space_feature["properties"]["local_geometry"]["type"] == "Polygon"
    assert space_feature["properties"]["professional"]["space"]["space_type"] == "corridor"
    door_feature = features_by_name["入口"]
    assert door_feature["properties"]["professional"]["door"]["is_entrance"] is True
    connector_section = doc["connectors"][0]
    assert connector_section["name"] == "楼梯"
    assert connector_section["connector_type"] == "stairs"
    assert connector_section["floor_ids"] == [1, 2]
    assert len(connector_section["positions"]) == 2
    floor_section = doc["floors"][0]
    assert floor_section["anchor"]["c"] == pytest.approx(121.4)
    assert floor_section["height_m"] == 4.0

    # GPX 导出：仅点（门、连接器）与线，面被跳过
    gpx_started = client.post(
        f"/api/v1/projects/{pid}/exports", headers=headers, json={"format": "gpx"}
    )
    assert gpx_started.status_code == 202, gpx_started.text
    gpx_task = _wait_task(client, headers, gpx_started.json()["task_id"])
    assert gpx_task["status"] == "done", gpx_task
    assert gpx_task["result"]["format"] == "gpx"
    assert gpx_task["result"]["objects"] == 2
    gpx_text = _download(gpx_task["result"]["download_url"]).decode("utf-8")
    assert gpx_text.startswith('<?xml version="1.0" encoding="UTF-8"?>')
    assert '<gpx version="1.1"' in gpx_text
    assert gpx_text.count("<wpt ") == 2
    assert "<trk>" not in gpx_text
    assert "东区农田" not in gpx_text  # 面要素不进入 GPX

    # 按区域导出 + 仅 objects：只含东区农田，无 floors/connectors 段
    region_started = client.post(
        f"/api/v1/projects/{pid}/exports",
        headers=headers,
        json={"format": "geojson", "include": ["objects"], "region_id": region_id},
    )
    assert region_started.status_code == 202, region_started.text
    region_task = _wait_task(client, headers, region_started.json()["task_id"])
    assert region_task["status"] == "done", region_task
    region_doc = json.loads(_download(region_task["result"]["download_url"]).decode("utf-8"))
    assert [item["id"] for item in region_doc["features"]] == [farm_in["id"]]
    assert "floors" not in region_doc
    assert "connectors" not in region_doc
    assert region_doc["metadata"]["include"] == ["objects"]
    assert region_doc["metadata"]["region_id"] == region_id
    assert {item["code"] for item in region_doc["object_types"]} == {"farm_plot"}

    # 权限与任务隔离
    stranger = accounts.register(prefix="es")
    stranger_headers = accounts.auth_headers(stranger)
    denied = client.post(f"/api/v1/projects/{pid}/exports", headers=stranger_headers, json={})
    assert denied.status_code == 403
    assert denied.json()["code"] == "FORBIDDEN"
    hidden_task = client.get(
        f"/api/v1/tasks/{task['task_id'] if 'task_id' in task else started.json()['task_id']}",
        headers=stranger_headers,
    )
    assert hidden_task.status_code == 404
    assert hidden_task.json()["code"] == "TASK_NOT_FOUND"
    missing_task = client.get(f"/api/v1/tasks/{uuid.uuid4()}", headers=headers)
    assert missing_task.status_code == 404
    assert missing_task.json()["code"] == "TASK_NOT_FOUND"

    # 参数校验与不存在的区域
    assert (
        client.post(f"/api/v1/projects/{pid}/exports", headers=headers, json={"format": "xml"})
        .status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/exports", headers=headers, json={"include": ["bad"]}
        ).status_code
        == 422
    )
    bad_region = client.post(
        f"/api/v1/projects/{pid}/exports",
        headers=headers,
        json={"region_id": str(uuid.uuid4())},
    )
    assert bad_region.status_code == 404


def test_import_roundtrip_objects_floors_connectors(accounts):
    _require_storage()
    client = accounts.client
    _owner, headers, ws_id, pid_a = _setup(accounts, "im", "导出源项目")

    layer = client.post(
        f"/api/v1/projects/{pid_a}/layers",
        headers=headers,
        json={"name": "底图", "default_visible": True, "style": {"color": "#ffffff"}},
    )
    assert layer.status_code == 201, layer.text
    layer_a_id = layer.json()["id"]
    type_id = _create_type(client, headers, pid_a)
    farm_root = _create_farm(
        client,
        headers,
        pid_a,
        type_id,
        {
            "name": "根地块",
            "geometry": FARM_IN,
            "layer_id": layer_a_id,
            "tags": ["t1"],
            "style": {"fill": "#00ff00"},
            "custom_attributes": {"title": "根"},
        },
    )
    farm_child = _create_farm(
        client,
        headers,
        pid_a,
        type_id,
        {
            "name": "子地块",
            "geometry": FARM_OUT,
            "parent_id": farm_root["id"],
            "custom_attributes": {"title": "子"},
        },
    )
    indoor = _setup_indoor(client, headers, pid_a)

    export_started = client.post(
        f"/api/v1/projects/{pid_a}/exports", headers=headers, json={"format": "geojson"}
    )
    assert export_started.status_code == 202, export_started.text
    export_task = _wait_task(client, headers, export_started.json()["task_id"])
    assert export_task["status"] == "done", export_task
    assert export_task["result"]["objects"] == 7
    export_bytes = _download(export_task["result"]["download_url"])
    doc = json.loads(export_bytes.decode("utf-8"))
    assert len(doc["features"]) == 7

    # 上传导出包作为附件
    file_id = _upload_file(client, headers, "export.geojson", "application/geo+json", export_bytes)

    # 目标项目 B（同 workspace）
    project_b = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws_id, "name": "导入目标项目"},
    )
    assert project_b.status_code == 201, project_b.text
    pid_b = project_b.json()["id"]

    import_started = client.post(
        f"/api/v1/projects/{pid_b}/imports",
        headers=headers,
        json={"format": "geojson", "attachment_id": file_id},
    )
    assert import_started.status_code == 202, import_started.text
    import_task = _wait_task(client, headers, import_started.json()["task_id"])
    assert import_task["kind"] == "import"
    assert import_task["status"] == "done", import_task
    assert import_task["error"] is None
    summary = import_task["result"]
    assert summary["errors_count"] == 0
    assert summary["errors"] == []
    assert summary["objects"] == 6  # 7 features 中 connector 经 connectors 段重建
    assert summary["floors"] == 2
    assert summary["connectors"] == 1
    assert summary["object_types_created"] == 1  # 仅 farm_plot；建筑/空间/门/连接器复用平台类型
    assert summary["layers_created"] == 1

    detail = client.get(f"/api/v1/projects/{pid_b}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["stats"] == {"regions": 0, "objects": 7, "floors": 2}

    layers_b = client.get(f"/api/v1/projects/{pid_b}/layers", headers=headers).json()
    assert len(layers_b) == 1
    layer_b = layers_b[0]
    assert layer_b["name"] == "底图"
    assert layer_b["id"] != layer_a_id
    assert layer_b["style"] == {"color": "#ffffff"}

    objects_b = client.get(
        f"/api/v1/projects/{pid_b}/objects", headers=headers, params={"page_size": 100}
    )
    assert objects_b.status_code == 200, objects_b.text
    by_name = {item["name"]: item for item in objects_b.json()["items"]}
    assert set(by_name) == {"根地块", "子地块", "1 号楼", "走廊", "二层房间", "入口", "楼梯"}
    root_b = by_name["根地块"]
    child_b = by_name["子地块"]
    assert root_b["id"] != farm_root["id"]
    assert root_b["layer_id"] == layer_b["id"]
    assert root_b["tags"] == ["t1"]
    assert root_b["style"] == {"fill": "#00ff00"}
    assert root_b["custom_attributes"] == {"title": "根"}
    assert root_b["geometry"]["type"] == "Polygon"
    assert child_b["parent_id"] == root_b["id"]
    assert child_b["id"] != farm_child["id"]

    building_b = by_name["1 号楼"]
    assert building_b["id"] != indoor["building_id"]
    building_detail = client.get(f"/api/v1/buildings/{building_b['id']}", headers=headers)
    assert building_detail.status_code == 200, building_detail.text
    floors_b = building_detail.json()["floors"]
    assert [f["name"] for f in floors_b] == ["1F", "2F"]
    assert [f["level_index"] for f in floors_b] == [1, 2]
    assert floors_b[0]["height_m"] == 4.0
    assert floors_b[0]["anchor"]["c"] == pytest.approx(121.4)
    floor_1_b = floors_b[0]

    corridor_b = by_name["走廊"]
    room_2f_b = by_name["二层房间"]
    assert corridor_b["floor_id"] == floors_b[0]["id"]
    assert room_2f_b["floor_id"] == floors_b[1]["id"]
    assert corridor_b["local_geometry"]["type"] == "Polygon"
    assert corridor_b["professional"]["space"]["space_type"] == "corridor"
    door_b = by_name["入口"]
    assert door_b["professional"]["door"]["space_a_id"] == corridor_b["id"]
    assert door_b["professional"]["door"]["is_entrance"] is True
    connector_b = by_name["楼梯"]

    # 导入后的楼层/房间/连接器可直接用于路径规划
    plan = client.post(
        "/api/v1/navigation/plan",
        headers=headers,
        json={
            "origin": {"kind": "object", "object_id": corridor_b["id"]},
            "destination": {"kind": "object", "object_id": room_2f_b["id"]},
        },
    )
    assert plan.status_code == 200, plan.text
    steps = plan.json()["steps"]
    assert [step["kind"] for step in steps] == ["indoor", "connector", "indoor"]
    assert steps[2]["floor_id"] == floors_b[1]["id"]

    # 9.5 锚定任务与 15.3 统一任务查询
    anchor = client.put(
        f"/api/v1/floors/{indoor['floor_1_id']}/anchor",
        headers=headers,
        json={"affine": ANCHOR},
    )
    assert anchor.status_code == 202, anchor.text
    anchor_task = _wait_task(client, headers, anchor.json()["task_id"])
    assert anchor_task["kind"] == "floor_reanchor"
    assert anchor_task["status"] == "done"
    assert anchor_task["result"] == {"updated": 2}
    stranger = accounts.register(prefix="im_s")
    stranger_headers = accounts.auth_headers(stranger)
    hidden = client.get(
        f"/api/v1/tasks/{anchor.json()['task_id']}", headers=stranger_headers
    )
    assert hidden.status_code == 404
    assert connector_b["id"] != indoor["connector_id"]
    assert floor_1_b["id"] != indoor["floor_1_id"]


def test_import_export_errors_and_task_permissions(accounts):
    _require_storage()
    client = accounts.client
    _owner, headers, _ws_id, pid = _setup(accounts, "ie", "错误项目")

    # 非 JSON → 任务 failed
    bad_file = _upload_file(client, headers, "bad.pdf", "application/pdf", b"not-json")
    started = client.post(
        f"/api/v1/projects/{pid}/imports",
        headers=headers,
        json={"format": "geojson", "attachment_id": bad_file},
    )
    assert started.status_code == 202, started.text
    task_id = started.json()["task_id"]
    task = _wait_task(client, headers, task_id)
    assert task["kind"] == "import"
    assert task["status"] == "failed"
    assert task["progress"] == 100
    assert task["result"] is None
    assert task["error"] and "JSON" in task["error"]

    # 任务仅发起者可查询
    stranger = accounts.register(prefix="is")
    stranger_headers = accounts.auth_headers(stranger)
    hidden = client.get(f"/api/v1/tasks/{task_id}", headers=stranger_headers)
    assert hidden.status_code == 404
    assert hidden.json()["code"] == "TASK_NOT_FOUND"
    missing = client.get(f"/api/v1/tasks/{uuid.uuid4()}", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "TASK_NOT_FOUND"

    # 权限：他人不可对项目发起导入/导出
    assert (
        client.post(
            f"/api/v1/projects/{pid}/imports",
            headers=stranger_headers,
            json={"format": "geojson", "attachment_id": bad_file},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/exports", headers=stranger_headers, json={}
        ).status_code
        == 403
    )

    # 附件不存在 / 项目不存在 / 附件非本人 / 对象未上传
    assert (
        client.post(
            f"/api/v1/projects/{pid}/imports",
            headers=headers,
            json={"format": "geojson", "attachment_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{uuid.uuid4()}/imports",
            headers=headers,
            json={"format": "geojson", "attachment_id": bad_file},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{uuid.uuid4()}/exports", headers=headers, json={}
        ).status_code
        == 404
    )
    stranger_file = _upload_file(client, stranger_headers, "other.pdf", "application/pdf", b"{}")
    not_owner = client.post(
        f"/api/v1/projects/{pid}/imports",
        headers=headers,
        json={"format": "geojson", "attachment_id": stranger_file},
    )
    assert not_owner.status_code == 403
    assert not_owner.json()["code"] == "FORBIDDEN"

    ghost = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "file", "filename": "ghost.geojson", "mime": "application/geo+json", "size_bytes": 10},
    )
    assert ghost.status_code == 201
    ghost_started = client.post(
        f"/api/v1/projects/{pid}/imports",
        headers=headers,
        json={"format": "geojson", "attachment_id": ghost.json()["attachment_id"]},
    )
    assert ghost_started.status_code == 202
    ghost_task = _wait_task(client, headers, ghost_started.json()["task_id"])
    assert ghost_task["status"] == "failed"
    assert ghost_task["error"] and "导入文件" in ghost_task["error"]

    # 请求参数校验与不存在区域
    assert (
        client.post(
            f"/api/v1/projects/{pid}/exports", headers=headers, json={"format": "xml"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/exports", headers=headers, json={"include": ["bad"]}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/imports",
            headers=headers,
            json={"format": "gpx", "attachment_id": bad_file},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/projects/{pid}/exports",
            headers=headers,
            json={"region_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )
