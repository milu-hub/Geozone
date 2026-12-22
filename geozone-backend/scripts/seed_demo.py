"""GEOZONE 演示数据种子 + 端到端冒烟脚本（依赖已启动的 API，用标准库 urllib）。

用法（密码必须由环境变量提供，禁止写入代码）：
    DEMO_PASSWORD='你的强密码' python geozone-backend/scripts/seed_demo.py

可选环境变量：
    API_BASE=http://localhost:8000
    DEMO_OWNER_USERNAME=demo_owner
    DEMO_CONTRIBUTOR_USERNAME=demo_contributor
    DEMO_REVIEWER_USERNAME=demo_reviewer

流程：注册/登录 3 个账号（已存在则直接用密码登录）→ 创建演示项目、对象类型、图层、区域、
对象、收藏与手绘路线 → 贡献者提交 add 贡献并提交 → 审核员审核通过（若 API 未配置
REVIEWER_USERNAMES 包含审核员账号则提示跳过审核，不视为失败）→ 打印关键 ID。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

BASE = os.environ.get("API_BASE", "http://localhost:8000").rstrip("/")
PASSWORD = os.environ.get("DEMO_PASSWORD", "")
OWNER_USERNAME = os.environ.get("DEMO_OWNER_USERNAME", "demo_owner")
CONTRIB_USERNAME = os.environ.get("DEMO_CONTRIBUTOR_USERNAME", "demo_contributor")
REVIEWER_USERNAME = os.environ.get("DEMO_REVIEWER_USERNAME", "demo_reviewer")

PLOT_A = {
    "type": "Polygon",
    "coordinates": [[[120.02, 30.02], [120.08, 30.02], [120.08, 30.08], [120.02, 30.02]]],
}
PLOT_B = {
    "type": "Polygon",
    "coordinates": [[[120.09, 30.02], [120.15, 30.02], [120.15, 30.08], [120.09, 30.02]]],
}
REGION = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.2, 30.0], [120.2, 30.2], [120.0, 30.2], [120.0, 30.0]]],
}
POINT = {"type": "Point", "coordinates": [120.05, 30.05]}


def call(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    *,
    token: str | None = None,
    params: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    url = BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return exc.code, json.loads(raw) if raw else None


def ensure_account(username: str, nickname: str) -> tuple[str, dict[str, Any]]:
    status, body = call(
        "POST",
        "/api/v1/auth/register",
        {
            "username": username,
            "email": f"{username}@example.com",
            "password": PASSWORD,
            "nickname": nickname,
        },
    )
    if status == 201:
        return body["access_token"], body["user"]
    if status == 409:
        login_status, login_body = call(
            "POST",
            "/api/v1/auth/login",
            {"username_or_email": username, "password": PASSWORD},
        )
        if login_status == 200:
            return login_body["access_token"], login_body["user"]
        raise SystemExit(
            f"账号 {username} 已存在但使用 DEMO_PASSWORD 登录失败（{login_status}）"
        )
    raise SystemExit(f"注册账号 {username} 失败：{status} {body}")


def ok(status: int, expected: int, body: Any, label: str) -> Any:
    if status != expected:
        raise SystemExit(f"{label} 失败：HTTP {status} {body}")
    return body


def main() -> int:
    if not PASSWORD:
        print("请通过环境变量 DEMO_PASSWORD 提供演示账号密码（≥8 位且含字母数字）", file=sys.stderr)
        return 2
    status, health = call("GET", "/healthz")
    ok(status, 200, health, "健康检查")
    ready_status, ready = call("GET", "/readyz")
    if ready_status != 200:
        raise SystemExit(f"就绪检查失败：HTTP {ready_status} {ready}")

    owner_token, _owner = ensure_account(OWNER_USERNAME, "演示管理员")
    contrib_token, _contrib = ensure_account(CONTRIB_USERNAME, "演示贡献者")
    reviewer_token, _reviewer = ensure_account(REVIEWER_USERNAME, "演示审核员")
    print(f"账号就绪：{OWNER_USERNAME} / {CONTRIB_USERNAME} / {REVIEWER_USERNAME}")

    status, ws_page = call("GET", "/api/v1/workspaces", token=owner_token)
    workspaces = ok(status, 200, ws_page, "工作空间列表")["items"]
    ws_id = next(item["id"] for item in workspaces if item["type"] == "personal")

    suffix = uuid.uuid4().hex[:6]
    status, project = call(
        "POST",
        "/api/v1/projects",
        {"workspace_id": ws_id, "name": f"GEOZONE 演示村庄 {suffix}"},
        token=owner_token,
    )
    project = ok(status, 201, project, "创建项目")
    pid = project["id"]

    status, farm_type = call(
        "POST",
        f"/api/v1/projects/{pid}/object-types",
        {
            "code": "farm_plot",
            "name": "农田",
            "geometry_kind": "polygon",
            "attributes": [
                {"key": "crop", "label": "作物", "field_type": "text"},
                {"key": "area_mu", "label": "面积(亩)", "field_type": "number"},
            ],
        },
        token=owner_token,
    )
    farm_type = ok(status, 201, farm_type, "创建农田类型")
    status, poi_type = call(
        "POST",
        f"/api/v1/projects/{pid}/object-types",
        {
            "code": "poi",
            "name": "地点",
            "geometry_kind": "point",
            "attributes": [{"key": "category", "label": "类别", "field_type": "text"}],
        },
        token=owner_token,
    )
    poi_type = ok(status, 201, poi_type, "创建地点类型")
    status, layer = call(
        "POST",
        f"/api/v1/projects/{pid}/layers",
        {"name": "默认图层"},
        token=owner_token,
    )
    layer = ok(status, 201, layer, "创建图层")
    status, region = call(
        "POST",
        f"/api/v1/projects/{pid}/regions",
        {"name": "东片区", "geometry": REGION},
        token=owner_token,
    )
    region = ok(status, 201, region, "创建区域")

    object_ids: list[str] = []
    for name, geometry, attrs in (
        ("东区农田 A", PLOT_A, {"crop": "水稻", "area_mu": 12.5}),
        ("东区农田 B", PLOT_B, {"crop": "小麦", "area_mu": 8}),
    ):
        status, obj = call(
            "POST",
            f"/api/v1/projects/{pid}/objects",
            {
                "object_type_id": farm_type["id"],
                "layer_id": layer["id"],
                "region_id": region["id"],
                "name": name,
                "geometry": geometry,
                "tags": ["demo", "farm"],
                "custom_attributes": attrs,
                "visibility": "public",
                "status": "published",
            },
            token=owner_token,
        )
        obj = ok(status, 201, obj, f"创建对象 {name}")
        object_ids.append(obj["id"])

    status, poi = call(
        "POST",
        f"/api/v1/projects/{pid}/objects",
        {
            "object_type_id": poi_type["id"],
            "layer_id": layer["id"],
            "region_id": region["id"],
            "name": "村口小卖部",
            "geometry": POINT,
            "custom_attributes": {"category": "商店"},
        },
        token=owner_token,
    )
    poi = ok(status, 201, poi, "创建地点")
    object_ids.append(poi["id"])

    status, fav = call(
        "POST",
        "/api/v1/favorites",
        {"target_type": "object", "target_id": object_ids[0]},
        token=owner_token,
    )
    ok(status, 201, fav, "收藏对象")
    status, route = call(
        "POST",
        f"/api/v1/projects/{pid}/routes",
        {
            "name": "田间散步路线",
            "travel_mode": "foot",
            "points": [{"lat": 30.03, "lng": 120.03}, {"lat": 30.04, "lng": 120.12}],
        },
        token=owner_token,
    )
    route = ok(status, 201, route, "创建路线")

    # 公共贡献：contributor 提交 add → submit；reviewer approve（若未配置审核员则跳过）
    status, contribution = call(
        "POST",
        "/api/v1/contributions",
        {
            "contribution_type": "add",
            "payload": {
                "project_id": pid,
                "object_type_id": poi_type["id"],
                "layer_id": layer["id"],
                "region_id": region["id"],
                "name": "公共候车亭",
                "geometry": {"type": "Point", "coordinates": [120.11, 30.11]},
                "tags": ["demo", "public"],
            },
        },
        token=contrib_token,
    )
    contribution = ok(status, 201, contribution, "创建贡献")
    status, _submitted = call(
        "POST", f"/api/v1/contributions/{contribution['id']}/submit", token=contrib_token
    )
    ok(status, 200, _submitted, "提交贡献")
    status, reviewed = call(
        "POST",
        f"/api/v1/contributions/{contribution['id']}/review",
        {"decision": "approve", "comment": "演示审核通过"},
        token=reviewer_token,
    )
    published_object_id: str | None = None
    if status == 200:
        published_object_id = reviewed.get("published_object_id")
        print(f"贡献已审核发布：published_object_id={published_object_id}")
    elif status == 403:
        print(
            "[skip] 审核员未配置：请在 API 环境变量 REVIEWER_USERNAMES 中加入 "
            f"{REVIEWER_USERNAME} 后重新运行以体验审核发布"
        )
    else:
        raise SystemExit(f"审核失败：HTTP {status} {reviewed}")

    print("演示数据已创建：")
    print(f"  project_id={pid} name={project['name']}")
    print(f"  layer_id={layer['id']} region_id={region['id']} route_id={route['id']}")
    print(f"  object_ids={object_ids}")
    print(f"  farm_type_id={farm_type['id']} poi_type_id={poi_type['id']}")
    contribution_status = reviewed.get("status") if status == 200 else "submitted"
    print(f"  contribution_id={contribution['id']} status={contribution_status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
