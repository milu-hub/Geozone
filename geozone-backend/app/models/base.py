from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column
from uuid_utils import uuid7


def new_uuid() -> uuid.UUID:
    """UUIDv7（时间有序，B-tree 友好），由应用层生成（详细设计 3.1）。"""
    return uuid.UUID(bytes=uuid7().bytes)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UpdatedAtMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SoftDeleteMixin:
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def in_check(column: str, enum_cls: type[StrEnum], name: str) -> CheckConstraint:
    """varchar 列 + CHECK 约束生成器；禁止 PG 原生 ENUM（详细设计 3.4）。"""
    values = ", ".join(f"'{m.value}'" for m in enum_cls)
    return CheckConstraint(f"{column} IN ({values})", name=name)
