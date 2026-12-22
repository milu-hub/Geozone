"""add connectors.positions

Revision ID: 8f2c4a91d6b3
Revises: 3fc4a717998b
Create Date: 2026-12-22

接口 10.5 的跨层连接器以 positions（每层落点数组）表达电梯等多楼层落点；
from_pos / to_pos 继续保留为首/末落点镜像（详细设计 3.3.3 / 差异登记 #13）。
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '8f2c4a91d6b3'
down_revision: Union[str, None] = '3fc4a717998b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'connectors',
        sa.Column('positions', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('connectors', 'positions')
