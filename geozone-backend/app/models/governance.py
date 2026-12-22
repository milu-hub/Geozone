from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CreatedAtMixin, UpdatedAtMixin, in_check, new_uuid
from app.models.enums import (
    ContributionStatus,
    ContributionType,
    EditAction,
    GranteeType,
    PermissionLevel,
    ResourceType,
    ReviewDecision,
    VersionSource,
)


class Permission(Base, CreatedAtMixin):
    """permissions — 多态 ACL（资源 → user/workspace/public）。"""

    __tablename__ = "permissions"
    __table_args__ = (
        UniqueConstraint(
            "resource_type", "resource_id", "grantee_type", "grantee_id", "level", name="uq_perm"
        ),
        Index("idx_perm_resource", "resource_type", "resource_id"),
        in_check("resource_type", ResourceType, "ck_permissions_resource_type"),
        in_check("grantee_type", GranteeType, "ck_permissions_grantee_type"),
        in_check("level", PermissionLevel, "ck_permissions_level"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    resource_type: Mapped[str] = mapped_column(String(16), nullable=False)
    resource_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    grantee_type: Mapped[str] = mapped_column(String(16), nullable=False)
    grantee_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    level: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )


class MapVersion(Base, CreatedAtMixin):
    """map_versions — 项目级发布快照（manifest: object_id→version，指向 object_versions）。"""

    __tablename__ = "map_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "version_no", name="uq_version_no"),
        in_check("source", VersionSource, "ck_map_versions_source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_projects.id", ondelete="RESTRICT"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    manifest: Mapped[object] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )


class EditLog(Base, CreatedAtMixin):
    """edit_logs — 操作审计（仅摘要，历史内容以 object_versions 为准）。"""

    __tablename__ = "edit_logs"
    __table_args__ = (
        Index("idx_edit_logs_created", "created_at"),
        Index("idx_edit_logs_object", "object_id"),
        in_check("action", EditAction, "ck_edit_logs_action"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    object_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    old_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    new_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[object | None] = mapped_column(JSONB, nullable=True)


class ObjectVersion(Base, CreatedAtMixin):
    """object_versions — 对象全量版本快照（恢复与历史的数据基础）。"""

    __tablename__ = "object_versions"
    __table_args__ = (Index("idx_object_versions_created", "created_at"),)

    object_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[object] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )


class Contribution(Base, UpdatedAtMixin):
    """contributions — 公共贡献（状态机见详细设计 5.5）。"""

    __tablename__ = "contributions"
    __table_args__ = (
        in_check("contribution_type", ContributionType, "ck_contributions_type"),
        in_check("status", ContributionStatus, "ck_contributions_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    contribution_type: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[object] = mapped_column(JSONB, nullable=False)
    target_object_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ContributionStatus.DRAFT.value,
        server_default=ContributionStatus.DRAFT.value,
    )
    reject_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )


class Review(Base, CreatedAtMixin):
    """reviews — 审核记录。"""

    __tablename__ = "reviews"
    __table_args__ = (in_check("decision", ReviewDecision, "ck_reviews_decision"),)

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    contribution_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("contributions.id", ondelete="RESTRICT"), nullable=False
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
