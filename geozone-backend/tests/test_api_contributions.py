"""公共贡献与审核（17.x）集成测试：状态机、审核发布写入公共地图与 map_version、校验分支。"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.governance import MapVersion, Review

PLOT = {
    "type": "Polygon",
    "coordinates": [[[120.0, 30.0], [120.1, 30.0], [120.1, 30.1], [120.0, 30.0]]],
}
PLOT_2 = {
    "type": "Polygon",
    "coordinates": [[[120.2, 30.2], [120.3, 30.2], [120.3, 30.3], [120.2, 30.2]]],
}


@pytest.fixture
def set_reviewers():
    settings = get_settings()
    original = settings.reviewer_usernames

    def _set(*usernames: str) -> None:
        settings.reviewer_usernames = ",".join(usernames)

    yield _set
    settings.reviewer_usernames = original


def _setup_project(accounts, prefix: str = "ct") -> tuple[dict, dict[str, str], str, str]:
    owner = accounts.register(prefix=prefix)
    client = accounts.client
    headers = accounts.auth_headers(owner)
    ws_resp = client.get("/api/v1/workspaces", headers=headers)
    assert ws_resp.status_code == 200, ws_resp.text
    ws_id = next(i["id"] for i in ws_resp.json()["items"] if i["type"] == "personal")
    proj = client.post(
        "/api/v1/projects",
        headers=headers,
        json={"workspace_id": ws_id, "name": "公共地图项目"},
    )
    assert proj.status_code == 201, proj.text
    pid = proj.json()["id"]
    obj_type = client.post(
        f"/api/v1/projects/{pid}/object-types",
        headers=headers,
        json={"code": "poi", "name": "地点", "geometry_kind": "polygon", "attributes": []},
    )
    assert obj_type.status_code == 201, obj_type.text
    return owner, headers, pid, obj_type.json()["id"]


def _create_object(client, headers, pid: str, type_id: str, name: str = "原始地点") -> dict:
    resp = client.post(
        f"/api/v1/projects/{pid}/objects",
        headers=headers,
        json={"object_type_id": type_id, "name": name, "geometry": PLOT},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_contribution_add_approve_and_public_map(accounts, set_reviewers):
    client = accounts.client
    _owner, _headers, pid, type_id = _setup_project(accounts, "ca")
    contributor = accounts.register(prefix="cb")
    contributor_headers = accounts.auth_headers(contributor)
    reviewer = accounts.register(prefix="cr")
    reviewer_headers = accounts.auth_headers(reviewer)
    stranger = accounts.register(prefix="cs")
    stranger_headers = accounts.auth_headers(stranger)
    set_reviewers(reviewer["username"])

    payload = {
        "project_id": pid,
        "object_type_id": type_id,
        "name": "公共凉亭",
        "geometry": PLOT,
        "tags": ["public"],
        # 平台管理字段应被忽略并在发布时强制覆写
        "visibility": "private",
        "status": "draft",
    }
    created = client.post(
        "/api/v1/contributions",
        headers=contributor_headers,
        json={"contribution_type": "add", "payload": payload},
    )
    assert created.status_code == 201, created.text
    draft = created.json()
    assert draft["status"] == "draft"
    assert draft["contribution_type"] == "add"
    assert draft["user_id"] == contributor["id"]
    assert draft["target_object_id"] is None
    assert draft["payload"]["name"] == "公共凉亭"
    assert draft["submitted_at"] is None
    assert draft["reviewed_at"] is None
    assert draft["reviewed_by"] is None
    assert draft["published_object_id"] is None
    cid = draft["id"]

    # 列表：本人与 reviewer 可见，其他人不可见
    own_list = client.get("/api/v1/contributions", headers=contributor_headers)
    assert own_list.status_code == 200
    assert own_list.json()["total"] == 1
    reviewer_list = client.get("/api/v1/contributions", headers=reviewer_headers)
    assert reviewer_list.status_code == 200
    assert reviewer_list.json()["total"] == 1
    stranger_list = client.get("/api/v1/contributions", headers=stranger_headers)
    assert stranger_list.json()["total"] == 0

    # 提交/撤回状态机与越权
    assert (
        client.post(f"/api/v1/contributions/{cid}/submit", headers=stranger_headers).status_code
        == 403
    )
    submitted = client.post(f"/api/v1/contributions/{cid}/submit", headers=contributor_headers)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()["status"] == "submitted"
    assert submitted.json()["submitted_at"] is not None
    again = client.post(f"/api/v1/contributions/{cid}/submit", headers=contributor_headers)
    assert again.status_code == 409
    assert again.json()["code"] == "CONTRIBUTION_STATUS_INVALID"

    assert (
        client.post(f"/api/v1/contributions/{cid}/withdraw", headers=stranger_headers).status_code
        == 403
    )
    withdrawn = client.post(f"/api/v1/contributions/{cid}/withdraw", headers=contributor_headers)
    assert withdrawn.status_code == 200
    assert withdrawn.json()["status"] == "draft"
    assert withdrawn.json()["submitted_at"] is None
    not_submitted = client.post(
        f"/api/v1/contributions/{cid}/withdraw", headers=contributor_headers
    )
    assert not_submitted.status_code == 409
    assert not_submitted.json()["code"] == "CONTRIBUTION_STATUS_INVALID"

    resubmitted = client.post(f"/api/v1/contributions/{cid}/submit", headers=contributor_headers)
    assert resubmitted.status_code == 200
    assert resubmitted.json()["status"] == "submitted"

    # 非审核员不可审核
    forbidden_review = client.post(
        f"/api/v1/contributions/{cid}/review",
        headers=contributor_headers,
        json={"decision": "approve"},
    )
    assert forbidden_review.status_code == 403
    assert forbidden_review.json()["code"] == "FORBIDDEN"

    # 审核通过：写入公共地图 + 生成 map_version + 审核记录
    approved = client.post(
        f"/api/v1/contributions/{cid}/review",
        headers=reviewer_headers,
        json={"decision": "approve", "comment": "核实通过"},
    )
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "published"
    assert body["reviewed_by"] == reviewer["id"]
    assert body["reviewed_at"] is not None
    assert body["reject_reason"] is None
    object_id = body["published_object_id"]
    assert object_id is not None

    # 再次审核（已 publish）非法迁移
    reviewed_again = client.post(
        f"/api/v1/contributions/{cid}/review",
        headers=reviewer_headers,
        json={"decision": "reject"},
    )
    assert reviewed_again.status_code == 409
    assert reviewed_again.json()["code"] == "CONTRIBUTION_STATUS_INVALID"

    # 发布后的对象：public + published + owner=审核员；任何登录用户可读
    obj = client.get(f"/api/v1/objects/{object_id}", headers=contributor_headers)
    assert obj.status_code == 200, obj.text
    obj_body = obj.json()
    assert obj_body["name"] == "公共凉亭"
    assert obj_body["visibility"] == "public"
    assert obj_body["status"] == "published"
    assert obj_body["owner_id"] == reviewer["id"]
    assert obj_body["tags"] == ["public"]
    assert obj_body["version"] == 1
    assert client.get(f"/api/v1/objects/{object_id}", headers=stranger_headers).status_code == 200
    history = client.get(f"/api/v1/objects/{object_id}/history", headers=contributor_headers)
    assert history.status_code == 200
    assert len(history.json()) == 1

    # 项目版本记录：source=publish，描述包含贡献 ID，manifest 包含已发布对象
    versions = client.get(f"/api/v1/projects/{pid}/versions", headers=_headers)
    assert versions.status_code == 200
    assert versions.json()["total"] == 1
    version = versions.json()["items"][0]
    assert version["source"] == "publish"
    assert cid in (version["description"] or "")
    with SessionLocal() as db:
        row = db.scalar(select(MapVersion).where(MapVersion.project_id == uuid.UUID(pid)))
        assert row is not None
        assert row.manifest["objects"][object_id] == 1
        review = db.scalar(select(Review).where(Review.contribution_id == uuid.UUID(cid)))
        assert review is not None
        assert review.decision == "approve"
        assert review.comment == "核实通过"
        assert str(review.reviewer_id) == reviewer["id"]

    # 列表状态过滤
    assert (
        client.get(
            "/api/v1/contributions", headers=reviewer_headers, params={"status": "published"}
        ).json()["total"]
        == 1
    )
    assert (
        client.get(
            "/api/v1/contributions", headers=contributor_headers, params={"status": "published"}
        ).json()["total"]
        == 1
    )
    assert (
        client.get(
            "/api/v1/contributions", headers=stranger_headers, params={"status": "published"}
        ).json()["total"]
        == 0
    )
    assert (
        client.get(
            "/api/v1/contributions", headers=contributor_headers, params={"status": "draft"}
        ).json()["total"]
        == 0
    )
    assert (
        client.get(
            "/api/v1/contributions", headers=contributor_headers, params={"status": "bogus"}
        ).status_code
        == 422
    )


def test_contribution_modify_reject_and_validation(accounts, set_reviewers):
    client = accounts.client
    _owner, owner_headers, pid, type_id = _setup_project(accounts, "da")
    target = _create_object(client, owner_headers, pid, type_id, "原始地点")
    target_id = target["id"]

    contributor = accounts.register(prefix="db")
    contributor_headers = accounts.auth_headers(contributor)
    reviewer = accounts.register(prefix="dr")
    reviewer_headers = accounts.auth_headers(reviewer)
    set_reviewers(reviewer["username"])

    def submit_contribution(body: dict, headers=None):
        return client.post(
            "/api/v1/contributions", headers=headers or contributor_headers, json=body
        )

    # 校验分支
    add_missing_geom = submit_contribution(
        {
            "contribution_type": "add",
            "payload": {"project_id": pid, "object_type_id": type_id, "name": "无几何"},
        }
    )
    assert add_missing_geom.status_code == 422
    assert add_missing_geom.json()["code"] == "VALIDATION_ERROR"

    add_with_target = submit_contribution(
        {
            "contribution_type": "add",
            "target_object_id": target_id,
            "payload": {
                "project_id": pid,
                "object_type_id": type_id,
                "name": "带目标",
                "geometry": PLOT,
            },
        }
    )
    assert add_with_target.status_code == 422

    add_missing_project = submit_contribution(
        {
            "contribution_type": "add",
            "payload": {"object_type_id": type_id, "name": "缺项目", "geometry": PLOT},
        }
    )
    assert add_missing_project.status_code == 422

    add_bad_project = submit_contribution(
        {
            "contribution_type": "add",
            "payload": {
                "project_id": str(uuid.uuid4()),
                "object_type_id": type_id,
                "name": "项目不存在",
                "geometry": PLOT,
            },
        }
    )
    assert add_bad_project.status_code == 404
    assert add_bad_project.json()["code"] == "NOT_FOUND"

    modify_missing_target = submit_contribution(
        {"contribution_type": "modify", "payload": {"name": "新名称"}}
    )
    assert modify_missing_target.status_code == 422

    modify_empty_payload = submit_contribution(
        {"contribution_type": "modify", "target_object_id": target_id, "payload": {}}
    )
    assert modify_empty_payload.status_code == 422
    assert modify_empty_payload.json()["code"] == "VALIDATION_ERROR"

    modify_only_managed = submit_contribution(
        {
            "contribution_type": "modify",
            "target_object_id": target_id,
            "payload": {"visibility": "public", "status": "published", "version": 9},
        }
    )
    assert modify_only_managed.status_code == 422

    modify_unknown_target = submit_contribution(
        {
            "contribution_type": "modify",
            "target_object_id": str(uuid.uuid4()),
            "payload": {"name": "不存在对象"},
        }
    )
    assert modify_unknown_target.status_code == 404

    invalid_type = submit_contribution(
        {"contribution_type": "delete", "target_object_id": target_id, "payload": {"name": "x"}}
    )
    assert invalid_type.status_code == 422

    # 提交 modify（快照含平台管理字段，应被忽略；审核通过时强制 public/published）
    created = submit_contribution(
        {
            "contribution_type": "modify",
            "target_object_id": target_id,
            "payload": {
                "id": target_id,
                "project_id": pid,
                "version": 99,
                "visibility": "private",
                "status": "draft",
                "name": "改错的名字",
                "tags": ["fixed"],
                "geometry": PLOT_2,
            },
        }
    )
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    assert created.json()["target_object_id"] == target_id
    assert created.json()["status"] == "draft"

    # reviewer 可见他人贡献；无关用户不可见
    assert (
        client.get("/api/v1/contributions", headers=reviewer_headers).json()["total"] >= 1
    )
    assert (
        client.get(
            "/api/v1/contributions", headers=accounts.auth_headers(accounts.register(prefix="dx"))
        ).json()["total"]
        == 0
    )

    # 未提交状态不可审核、不可撤回
    review_draft = client.post(
        f"/api/v1/contributions/{cid}/review",
        headers=reviewer_headers,
        json={"decision": "approve"},
    )
    assert review_draft.status_code == 409
    assert review_draft.json()["code"] == "CONTRIBUTION_STATUS_INVALID"
    assert (
        client.post(f"/api/v1/contributions/{cid}/withdraw", headers=contributor_headers).status_code
        == 409
    )

    # 提交后驳回：记录 reject_reason，公共对象不变
    assert (
        client.post(f"/api/v1/contributions/{cid}/submit", headers=contributor_headers).status_code
        == 200
    )
    rejected = client.post(
        f"/api/v1/contributions/{cid}/review",
        headers=reviewer_headers,
        json={"decision": "reject", "comment": "请补充来源"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["reject_reason"] == "请补充来源"
    assert rejected.json()["published_object_id"] is None
    # 终态不可再迁移
    for action in ("submit", "withdraw"):
        resp = client.post(f"/api/v1/contributions/{cid}/{action}", headers=contributor_headers)
        assert resp.status_code == 409
        assert resp.json()["code"] == "CONTRIBUTION_STATUS_INVALID"
    assert (
        client.post(
            f"/api/v1/contributions/{cid}/review",
            headers=reviewer_headers,
            json={"decision": "approve"},
        ).status_code
        == 409
    )
    unchanged = client.get(f"/api/v1/objects/{target_id}", headers=owner_headers)
    assert unchanged.status_code == 200
    assert unchanged.json()["name"] == "原始地点"
    assert unchanged.json()["visibility"] == "private"
    assert unchanged.json()["status"] == "draft"
    assert unchanged.json()["version"] == 1
    assert (
        client.get(
            f"/api/v1/objects/{target_id}",
            headers=accounts.auth_headers(accounts.register(prefix="dy")),
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/projects/{pid}/versions", headers=owner_headers).json()["total"] == 0
    )

    # 审核通过的 modify：更新对象、强制 public+published、递增版本并生成 map_version
    approved_contribution = submit_contribution(
        {
            "contribution_type": "modify",
            "target_object_id": target_id,
            "payload": {"name": "审核后名称", "tags": ["ok"], "visibility": "private"},
        }
    )
    assert approved_contribution.status_code == 201, approved_contribution.text
    cid2 = approved_contribution.json()["id"]
    assert (
        client.post(
            f"/api/v1/contributions/{cid2}/submit", headers=contributor_headers
        ).status_code
        == 200
    )
    approved = client.post(
        f"/api/v1/contributions/{cid2}/review",
        headers=reviewer_headers,
        json={"decision": "approve"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "published"
    assert approved.json()["published_object_id"] == target_id
    updated = client.get(f"/api/v1/objects/{target_id}", headers=owner_headers)
    assert updated.status_code == 200
    updated_body = updated.json()
    assert updated_body["name"] == "审核后名称"
    assert updated_body["tags"] == ["ok"]
    assert updated_body["visibility"] == "public"
    assert updated_body["status"] == "published"
    assert updated_body["version"] == 2
    history = client.get(f"/api/v1/objects/{target_id}/history", headers=owner_headers)
    assert len(history.json()) == 2
    versions = client.get(f"/api/v1/projects/{pid}/versions", headers=owner_headers)
    assert versions.status_code == 200
    assert versions.json()["total"] == 1
    with SessionLocal() as db:
        row = db.scalar(select(MapVersion).where(MapVersion.project_id == uuid.UUID(pid)))
        assert row is not None
        assert row.manifest["objects"][target_id] == 2

    # fix 类型同样走更新发布路径
    fix_contribution = submit_contribution(
        {
            "contribution_type": "fix",
            "target_object_id": target_id,
            "payload": {"description": "补充说明"},
        }
    )
    assert fix_contribution.status_code == 201, fix_contribution.text
    cid3 = fix_contribution.json()["id"]
    assert (
        client.post(
            f"/api/v1/contributions/{cid3}/submit", headers=contributor_headers
        ).status_code
        == 200
    )
    fixed = client.post(
        f"/api/v1/contributions/{cid3}/review",
        headers=reviewer_headers,
        json={"decision": "approve"},
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["status"] == "published"
    fixed_obj = client.get(f"/api/v1/objects/{target_id}", headers=owner_headers).json()
    assert fixed_obj["description"] == "补充说明"
    assert fixed_obj["version"] == 3
    assert fixed_obj["visibility"] == "public"
    assert fixed_obj["status"] == "published"
    assert (
        client.get(f"/api/v1/projects/{pid}/versions", headers=owner_headers).json()["total"] == 2
    )
