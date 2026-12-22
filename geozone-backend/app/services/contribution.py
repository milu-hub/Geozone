"""公共贡献与审核服务（接口 17.1~17.5，详细设计 5.5）。

状态机：draft --submit--> submitted --approve--> published / --reject--> rejected；
提交者可 withdraw（submitted→draft），非法迁移统一 409 CONTRIBUTION_STATUS_INVALID。
审核员由配置 REVIEWER_USERNAMES 指定（课设阶段由平台管理员账号兼任）。
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import (
    ContributionStatusInvalid,
    Forbidden,
    NotFound,
    ValidationFailed,
)
from app.models.enums import (
    ContributionStatus,
    ContributionType,
    ReviewDecision,
    VersionSource,
)
from app.models.governance import Contribution, MapVersion, Review
from app.models.user import User
from app.repositories.contribution import ContributionRepository, ReviewRepository
from app.repositories.object import ObjectRepository
from app.repositories.object_type import ObjectTypeRepository
from app.repositories.project import MapVersionRepository, ProjectRepository
from app.schemas.common import Page
from app.schemas.contribution import (
    ContributionCreateRequest,
    ContributionOut,
    ContributionReviewRequest,
)
from app.schemas.object import (
    ObjectCreateRequest,
    ObjectUpdateFields,
    ObjectUpdateRequest,
)
from app.services.cache_invalidation import invalidate_object_write_caches
from app.services.object import ObjectService

logger = logging.getLogger("geozone.contribution")

# 贡献快照允许携带的对象字段；visibility/status/owner/version 等平台管理字段一律忽略并强制覆写
_PAYLOAD_KEYS = frozenset(
    {
        "name",
        "description",
        "geometry",
        "local_geometry",
        "floor_id",
        "layer_id",
        "region_id",
        "parent_id",
        "tags",
        "style",
        "custom_attributes",
        "professional",
    }
)


def _is_reviewer(user: User) -> bool:
    return user.username in get_settings().reviewer_usernames_set


def _now() -> datetime:
    return datetime.now(UTC)


def _to_out(
    contribution: Contribution, *, published_object_id: uuid.UUID | None = None
) -> ContributionOut:
    payload = (
        cast(dict[str, Any], contribution.payload)
        if isinstance(contribution.payload, dict)
        else {}
    )
    return ContributionOut(
        id=contribution.id,
        user_id=contribution.user_id,
        contribution_type=contribution.contribution_type,
        payload=payload,
        target_object_id=contribution.target_object_id,
        status=contribution.status,
        reject_reason=contribution.reject_reason,
        submitted_at=contribution.submitted_at,
        reviewed_at=contribution.reviewed_at,
        reviewed_by=contribution.reviewed_by,
        created_at=contribution.created_at,
        updated_at=contribution.updated_at,
        published_object_id=published_object_id,
    )


def _payload_error(exc: PydanticValidationError) -> ValidationFailed:
    errors = exc.errors(include_url=False)
    if errors:
        first = errors[0]
        field = ".".join(str(part) for part in first["loc"])
        reason = str(first["msg"])
    else:
        field, reason = "", str(exc)
    return ValidationFailed("贡献快照校验失败", details={"field": field, "reason": reason})


def _require_uuid(payload: dict[str, Any], key: str) -> uuid.UUID:
    raw = payload.get(key)
    if raw is None:
        raise ValidationFailed(f"贡献快照缺少 {key}")
    try:
        return uuid.UUID(str(raw))
    except (ValueError, AttributeError) as exc:
        raise ValidationFailed(f"{key} 不是合法的 UUID") from exc


def _validate_add_payload(
    db: Session, payload: dict[str, Any]
) -> tuple[uuid.UUID, ObjectCreateRequest]:
    project_id = _require_uuid(payload, "project_id")
    object_type_id = _require_uuid(payload, "object_type_id")
    fields = {key: value for key, value in payload.items() if key in _PAYLOAD_KEYS}
    try:
        request = ObjectCreateRequest.model_validate(
            {
                **fields,
                "object_type_id": object_type_id,
                "visibility": "public",
                "status": "published",
            }
        )
    except PydanticValidationError as exc:
        raise _payload_error(exc) from exc
    if request.geometry is None and request.local_geometry is None:
        raise ValidationFailed("贡献对象快照缺少几何数据")

    project = ProjectRepository.get(db, project_id)
    if project is None:
        raise NotFound("目标项目不存在")
    object_type = ObjectTypeRepository.get(db, object_type_id)
    if object_type is None:
        raise NotFound("对象类型不存在")
    if object_type.project_id not in (None, project_id):
        raise ValidationFailed("对象类型不属于该项目")
    return project_id, request


def _validate_update_fields(payload: dict[str, Any]) -> ObjectUpdateFields:
    raw_fields = {key: value for key, value in payload.items() if key in _PAYLOAD_KEYS}
    if not raw_fields:
        raise ValidationFailed("贡献快照不包含可更新字段")
    try:
        return ObjectUpdateFields.model_validate(raw_fields)
    except PydanticValidationError as exc:
        raise _payload_error(exc) from exc


def _load(db: Session, contribution_id: uuid.UUID) -> Contribution:
    contribution = ContributionRepository.get(db, contribution_id)
    if contribution is None:
        raise NotFound("贡献不存在")
    return contribution


def _require_owner(contribution: Contribution, user: User) -> None:
    if contribution.user_id != user.id:
        raise Forbidden("只能操作自己的贡献")


def _publish(
    db: Session, reviewer: User, contribution: Contribution
) -> tuple[uuid.UUID, uuid.UUID]:
    """审核通过：写入公共地图（public + published），并生成项目级 map_version。"""
    payload = (
        cast(dict[str, Any], contribution.payload)
        if isinstance(contribution.payload, dict)
        else {}
    )

    if contribution.contribution_type == ContributionType.ADD.value:
        project_id, create_request = _validate_add_payload(db, payload)
        project = ProjectRepository.get(db, project_id, for_update=True)
        if project is None:
            raise NotFound("目标项目不存在")
        created = ObjectService._create_impl(
            db,
            reviewer,
            project_id,
            create_request,
            commit=False,
        )
        object_id = created.id
    else:
        if contribution.target_object_id is None:
            raise ValidationFailed("modify/fix 贡献必须指定 target_object_id")
        target = ObjectRepository.get(db, contribution.target_object_id, for_update=True)
        if target is None:
            raise NotFound("目标对象不存在")
        project_id = target.project_id
        project = ProjectRepository.get(db, project_id, for_update=True)
        if project is None:
            raise NotFound("目标项目不存在")
        fields = _validate_update_fields(payload)
        update_data = fields.model_dump(exclude_unset=True)
        update_data.update(
            {
                "expected_version": target.version,
                "visibility": "public",
                "status": "published",
            }
        )
        update_request = ObjectUpdateRequest.model_validate(update_data)
        ObjectService._apply_update(db, reviewer, target, update_request, commit=False)
        object_id = target.id

    version_no = MapVersionRepository.max_version_no(db, project_id) + 1
    manifest = {"objects": ObjectRepository.published_manifest(db, project_id)}
    MapVersionRepository.add(
        db,
        MapVersion(
            project_id=project_id,
            version_no=version_no,
            source=VersionSource.PUBLISH.value,
            description=f"公共贡献发布 {contribution.id}",
            manifest=manifest,
            created_by=reviewer.id,
        ),
    )
    db.flush()
    return object_id, project_id


class ContributionService:
    @staticmethod
    def create(
        db: Session, user: User, payload: ContributionCreateRequest
    ) -> ContributionOut:
        if payload.contribution_type == ContributionType.ADD.value:
            if payload.target_object_id is not None:
                raise ValidationFailed("add 贡献不能指定 target_object_id")
            _validate_add_payload(db, payload.payload)
        else:
            if payload.target_object_id is None:
                raise ValidationFailed("modify/fix 贡献必须指定 target_object_id")
            target = ObjectRepository.get(db, payload.target_object_id)
            if target is None:
                raise NotFound("目标对象不存在")
            _validate_update_fields(payload.payload)

        contribution = Contribution(
            user_id=user.id,
            contribution_type=payload.contribution_type,
            payload=payload.payload,
            target_object_id=payload.target_object_id,
            status=ContributionStatus.DRAFT.value,
        )
        ContributionRepository.add(db, contribution)
        db.commit()
        db.refresh(contribution)
        logger.info(
            "contribution created id=%s user=%s type=%s target=%s",
            contribution.id,
            user.id,
            contribution.contribution_type,
            contribution.target_object_id,
        )
        return _to_out(contribution)

    @staticmethod
    def submit(db: Session, user: User, contribution_id: uuid.UUID) -> ContributionOut:
        contribution = _load(db, contribution_id)
        _require_owner(contribution, user)
        if contribution.status != ContributionStatus.DRAFT.value:
            raise ContributionStatusInvalid(details={"status": contribution.status})
        contribution.status = ContributionStatus.SUBMITTED.value
        contribution.submitted_at = _now()
        db.commit()
        db.refresh(contribution)
        return _to_out(contribution)

    @staticmethod
    def withdraw(db: Session, user: User, contribution_id: uuid.UUID) -> ContributionOut:
        contribution = _load(db, contribution_id)
        _require_owner(contribution, user)
        if contribution.status != ContributionStatus.SUBMITTED.value:
            raise ContributionStatusInvalid(details={"status": contribution.status})
        contribution.status = ContributionStatus.DRAFT.value
        contribution.submitted_at = None
        db.commit()
        db.refresh(contribution)
        return _to_out(contribution)

    @staticmethod
    def list_contributions(
        db: Session,
        user: User,
        *,
        status: str | None,
        page: int,
        page_size: int,
    ) -> Page[ContributionOut]:
        reviewer = _is_reviewer(user)
        items, total = ContributionRepository.list(
            db,
            user_id=None if reviewer else user.id,
            status=status,
            page=page,
            page_size=page_size,
        )
        return Page(
            items=[_to_out(item) for item in items],
            page=page,
            page_size=page_size,
            total=total,
        )

    @staticmethod
    def review(
        db: Session,
        user: User,
        contribution_id: uuid.UUID,
        payload: ContributionReviewRequest,
    ) -> ContributionOut:
        if not _is_reviewer(user):
            raise Forbidden("需要审核员权限")
        contribution = _load(db, contribution_id)
        if contribution.status != ContributionStatus.SUBMITTED.value:
            raise ContributionStatusInvalid(details={"status": contribution.status})

        published_object_id: uuid.UUID | None = None
        published_project_id: uuid.UUID | None = None
        try:
            if payload.decision == ReviewDecision.APPROVE.value:
                published_object_id, published_project_id = _publish(
                    db, user, contribution
                )
                contribution.status = ContributionStatus.PUBLISHED.value
                contribution.reject_reason = None
            else:
                contribution.status = ContributionStatus.REJECTED.value
                contribution.reject_reason = payload.comment
            contribution.reviewed_at = _now()
            contribution.reviewed_by = user.id
            ReviewRepository.add(
                db,
                Review(
                    contribution_id=contribution.id,
                    reviewer_id=user.id,
                    decision=payload.decision,
                    comment=payload.comment,
                ),
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        if published_object_id is not None and published_project_id is not None:
            published_obj = ObjectRepository.get(db, published_object_id)
            if published_obj is not None:
                invalidate_object_write_caches(db, published_project_id, [published_obj])
        db.refresh(contribution)
        logger.info(
            "contribution reviewed id=%s decision=%s reviewer=%s status=%s object=%s",
            contribution.id,
            payload.decision,
            user.id,
            contribution.status,
            published_object_id,
        )
        return _to_out(contribution, published_object_id=published_object_id)
