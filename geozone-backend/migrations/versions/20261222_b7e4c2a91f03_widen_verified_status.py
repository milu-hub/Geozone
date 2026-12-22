"""widen verified_status to varchar(32)

Revision ID: b7e4c2a91f03
Revises: 8f2c4a91d6b3
Create Date: 2026-12-22

verified_status 枚举包含 platform_verified（17 字符），原 varchar(16) 无法容纳；
按详细设计 varchar + CHECK 约定将 roads/connectors.verified_status 拓宽为 varchar(32)
（差异登记 #16）。Expand 兼容变更：仅放宽长度，PostgreSQL 不重写表。
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7e4c2a91f03"
down_revision: Union[str, None] = "8f2c4a91d6b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("roads", "connectors")


def upgrade() -> None:
    for table in _TABLES:
        op.alter_column(
            table,
            "verified_status",
            existing_type=sa.String(length=16),
            type_=sa.String(length=32),
            existing_nullable=False,
        )


def downgrade() -> None:
    # 若已有 platform_verified（17 字符）数据，缩回 varchar(16) 会失败或截断：明确报错避免静默丢数据
    conn = op.get_bind()
    for table in _TABLES:
        count = conn.execute(
            sa.text(f"SELECT count(*) FROM {table} WHERE length(verified_status) > 16")
        ).scalar()
        if count:
            raise RuntimeError(
                f"{table}.verified_status 存在 {count} 条长度超过 16 的记录（如 platform_verified），"
                "无法安全降级为 varchar(16)"
            )
    for table in _TABLES:
        op.alter_column(
            table,
            "verified_status",
            existing_type=sa.String(length=32),
            type_=sa.String(length=16),
            existing_nullable=False,
        )
