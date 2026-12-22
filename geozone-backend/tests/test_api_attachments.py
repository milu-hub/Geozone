"""附件模块（14.1~14.3）集成测试：真实 RustFS 上传/确认/下载、校验与资源权限。"""

from __future__ import annotations

import urllib.error
import urllib.request
import uuid

import pytest

DATA = b"0123456789ab"  # 12 bytes
DATA_2 = b"JPEGDATA-12345"  # 13 bytes
POLY = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.0]]],
}


def _require_storage() -> None:
    try:
        from app.core.config import get_settings
        from app.core.storage import get_storage_client

        settings = get_settings()
        client = get_storage_client()
        if not client.bucket_exists(settings.s3_bucket):
            pytest.skip("对象存储桶未就绪（需 docker compose up storage）")
    except Exception:  # noqa: BLE001
        pytest.skip("对象存储不可用（需 docker compose up storage）")


def _http_put(url: str, data: bytes, content_type: str = "application/octet-stream") -> int:
    request = urllib.request.Request(url, data=data, method="PUT")
    request.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


def _http_get(url: str) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()


def _setup_account(accounts, prefix: str) -> tuple[dict, dict, str]:
    account = accounts.register(prefix=prefix)
    headers = accounts.auth_headers(account)
    client = accounts.client
    ws = client.get("/api/v1/workspaces", headers=headers).json()
    ws_id = next(item["id"] for item in ws["items"] if item["type"] == "personal")
    project = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws_id, "name": f"{prefix}项目"},
    )
    assert project.status_code == 201, project.text
    return account, headers, project.json()["id"]


def _upload_attachment(
    client,
    headers: dict,
    *,
    kind: str,
    filename: str,
    mime: str,
    data: bytes,
) -> tuple[str, dict]:
    """presign → PUT 直传 → confirm，返回 (attachment_id, confirm 元数据)。"""
    presign = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": kind, "filename": filename, "mime": mime, "size_bytes": len(data)},
    )
    assert presign.status_code == 201, presign.text
    body = presign.json()
    assert _http_put(body["upload_url"], data, mime) == 200
    confirm = client.post(
        f"/api/v1/attachments/{body['attachment_id']}/confirm", headers=headers
    )
    assert confirm.status_code == 200, confirm.text
    return body["attachment_id"], confirm.json()


def test_attachment_presign_confirm_download(accounts):
    _require_storage()
    client = accounts.client
    _owner, headers, _ = _setup_account(accounts, "at")

    # 14.1 申请上传
    presign = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "image", "filename": "photo.png", "mime": "image/png", "size_bytes": len(DATA)},
    )
    assert presign.status_code == 201, presign.text
    body = presign.json()
    assert set(body) == {"attachment_id", "upload_url", "expires_in"}
    attachment_id = body["attachment_id"]
    assert uuid.UUID(attachment_id)
    assert body["expires_in"] == 900
    assert body["upload_url"].startswith("http://localhost:9000/geozone/attachments/")
    assert "X-Amz-Signature=" in body["upload_url"]
    assert "/photo.png" in body["upload_url"]

    # 14.2 客户端 PUT 直传后确认：HEAD 校验存在与大小
    assert _http_put(body["upload_url"], DATA, "image/png") == 200
    confirm = client.post(f"/api/v1/attachments/{attachment_id}/confirm", headers=headers)
    assert confirm.status_code == 200, confirm.text
    meta = confirm.json()
    assert meta["id"] == attachment_id
    assert meta["kind"] == "image"
    assert meta["filename"] == "photo.png"
    assert meta["mime"] == "image/png"
    assert meta["size_bytes"] == len(DATA)
    assert meta["width"] is None and meta["height"] is None and meta["checksum"] is None
    assert meta["created_at"]
    assert "file_key" not in meta
    # 重复确认幂等
    assert (
        client.post(f"/api/v1/attachments/{attachment_id}/confirm", headers=headers).status_code
        == 200
    )

    # 14.3 下载 URL：属主可获取并成功下载
    url_resp = client.get(f"/api/v1/attachments/{attachment_id}/url", headers=headers)
    assert url_resp.status_code == 200, url_resp.text
    url_body = url_resp.json()
    assert url_body["expires_in"] == 600
    assert "X-Amz-Signature=" in url_body["download_url"]
    status, content = _http_get(url_body["download_url"])
    assert status == 200
    assert content == DATA

    # 他人无权限：下载 403、确认 403、不存在 404
    stranger = accounts.register(prefix="as")
    stranger_headers = accounts.auth_headers(stranger)
    forbidden_url = client.get(
        f"/api/v1/attachments/{attachment_id}/url", headers=stranger_headers
    )
    assert forbidden_url.status_code == 403
    assert forbidden_url.json()["code"] == "FORBIDDEN"
    forbidden_confirm = client.post(
        f"/api/v1/attachments/{attachment_id}/confirm", headers=stranger_headers
    )
    assert forbidden_confirm.status_code == 403
    missing_id = str(uuid.uuid4())
    assert (
        client.get(f"/api/v1/attachments/{missing_id}/url", headers=headers).status_code == 404
    )
    assert (
        client.post(f"/api/v1/attachments/{missing_id}/confirm", headers=headers).status_code
        == 404
    )

    # MIME 规范化（大小写/参数）后仍在白名单内
    normalized = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={
            "kind": "image",
            "filename": "norm.png",
            "mime": "IMAGE/PNG; charset=binary",
            "size_bytes": 10,
        },
    )
    assert normalized.status_code == 201, normalized.text

    # 14.1 错误：MIME 不在白名单 415、超过 20MB 413、边界值通过
    bad_mime = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "file", "filename": "a.zip", "mime": "application/zip", "size_bytes": 10},
    )
    assert bad_mime.status_code == 415
    assert bad_mime.json()["code"] == "MIME_NOT_ALLOWED"
    too_large = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={
            "kind": "file",
            "filename": "big.pdf",
            "mime": "application/pdf",
            "size_bytes": 20 * 1024 * 1024 + 1,
        },
    )
    assert too_large.status_code == 413
    assert too_large.json()["code"] == "FILE_TOO_LARGE"
    boundary = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={
            "kind": "file",
            "filename": "max.pdf",
            "mime": "application/pdf",
            "size_bytes": 20 * 1024 * 1024,
        },
    )
    assert boundary.status_code == 201, boundary.text

    # 确认时对象不存在 / 大小不一致 → 404 UPLOAD_NOT_FOUND
    never_uploaded = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "floor_plan", "filename": "plan.png", "mime": "image/png", "size_bytes": 10},
    ).json()
    missing_confirm = client.post(
        f"/api/v1/attachments/{never_uploaded['attachment_id']}/confirm", headers=headers
    )
    assert missing_confirm.status_code == 404
    assert missing_confirm.json()["code"] == "UPLOAD_NOT_FOUND"

    mismatch = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "file", "filename": "doc.pdf", "mime": "application/pdf", "size_bytes": 99},
    ).json()
    assert _http_put(mismatch["upload_url"], DATA, "application/pdf") == 200
    mismatch_confirm = client.post(
        f"/api/v1/attachments/{mismatch['attachment_id']}/confirm", headers=headers
    )
    assert mismatch_confirm.status_code == 404
    assert mismatch_confirm.json()["code"] == "UPLOAD_NOT_FOUND"
    assert mismatch_confirm.json()["details"] == {"expected": 99, "actual": len(DATA)}

    # 请求校验失败（422）
    for payload in (
        {"kind": "video", "filename": "a.png", "mime": "image/png", "size_bytes": 10},
        {"kind": "image", "filename": "a/b.png", "mime": "image/png", "size_bytes": 10},
        {"kind": "image", "filename": "..", "mime": "image/png", "size_bytes": 10},
        {"kind": "image", "filename": "bad\u0001.png", "mime": "image/png", "size_bytes": 10},
        {"kind": "image", "filename": "a.png", "mime": "image/png", "size_bytes": 0},
        {"kind": "image", "filename": "", "mime": "image/png", "size_bytes": 10},
        {"kind": "image", "filename": "a.png", "mime": "", "size_bytes": 10},
    ):
        bad = client.post("/api/v1/attachments/presign", headers=headers, json=payload)
        assert bad.status_code == 422, payload
        assert bad.json()["code"] == "VALIDATION_ERROR"


def test_attachment_resource_sharing(accounts):
    _require_storage()
    client = accounts.client
    _owner, headers, pid = _setup_account(accounts, "ar")

    plan_id, _ = _upload_attachment(
        client,
        headers,
        kind="floor_plan",
        filename="floor1.png",
        mime="image/png",
        data=DATA,
    )
    stranger = accounts.register(prefix="av")
    stranger_headers = accounts.auth_headers(stranger)
    assert (
        client.get(f"/api/v1/attachments/{plan_id}/url", headers=stranger_headers).status_code
        == 403
    )

    # 楼层底图引用：建筑 public + published 后，他人可凭资源 view 权限下载
    building = client.post(
        f"/api/v1/projects/{pid}/buildings",
        headers=headers,
        json={"name": "1 号楼", "visibility": "public"},
    )
    assert building.status_code == 201, building.text
    building_id = building.json()["id"]
    floor = client.post(
        f"/api/v1/buildings/{building_id}/floors",
        headers=headers,
        json={"name": "1F", "level_index": 1},
    )
    assert floor.status_code == 201, floor.text
    floor_id = floor.json()["id"]
    patched_floor = client.patch(
        f"/api/v1/floors/{floor_id}",
        headers=headers,
        json={"base_attachment_id": plan_id, "expected_version": 1},
    )
    assert patched_floor.status_code == 200, patched_floor.text
    assert patched_floor.json()["base_attachment_id"] == plan_id
    # 建筑仍是 draft：public 但未发布，对他人不可见
    assert (
        client.get(f"/api/v1/attachments/{plan_id}/url", headers=stranger_headers).status_code
        == 403
    )
    published = client.patch(
        f"/api/v1/objects/{building_id}",
        headers=headers,
        json={"status": "published", "expected_version": 1},
    )
    assert published.status_code == 200, published.text
    stranger_url = client.get(f"/api/v1/attachments/{plan_id}/url", headers=stranger_headers)
    assert stranger_url.status_code == 200, stranger_url.text
    status, content = _http_get(stranger_url.json()["download_url"])
    assert status == 200 and content == DATA

    # 对象自定义字段引用：对象 public + published 后他人可下载
    cover_plan_id, _ = _upload_attachment(
        client,
        headers,
        kind="image",
        filename="cover.jpg",
        mime="image/jpeg",
        data=DATA_2,
    )
    assert (
        client.get(
            f"/api/v1/attachments/{cover_plan_id}/url", headers=stranger_headers
        ).status_code
        == 403
    )
    obj_type = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={
            "code": "poi_img",
            "name": "图文地点",
            "geometry_kind": "polygon",
            "attributes": [{"key": "cover", "label": "封面", "field_type": "image"}],
        },
    )
    assert obj_type.status_code == 201, obj_type.text
    obj = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={
            "object_type_id": obj_type.json()["id"],
            "name": "带封面的地点",
            "geometry": POLY,
            "visibility": "public",
            "status": "published",
            "custom_attributes": {"cover": cover_plan_id},
        },
    )
    assert obj.status_code == 201, obj.text
    cover_url = client.get(
        f"/api/v1/attachments/{cover_plan_id}/url", headers=stranger_headers
    )
    assert cover_url.status_code == 200, cover_url.text
    status, content = _http_get(cover_url.json()["download_url"])
    assert status == 200 and content == DATA_2

    # 未被任何可见资源引用的附件：他人仍 403，属主仍可获取 URL
    unrelated = client.post(
        "/api/v1/attachments/presign",
        headers=headers,
        json={"kind": "file", "filename": "private.pdf", "mime": "application/pdf", "size_bytes": 8},
    )
    assert unrelated.status_code == 201
    unrelated_id = unrelated.json()["attachment_id"]
    assert (
        client.get(
            f"/api/v1/attachments/{unrelated_id}/url", headers=stranger_headers
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/attachments/{unrelated_id}/url", headers=headers).status_code == 200
    )
