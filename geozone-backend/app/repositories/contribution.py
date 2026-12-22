"""公共贡献与审核数据访问（接口 17.x，详细设计 3.3.4 / 5.5）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.governance import Contribution, Review


class ContributionRepository:
    @staticmethod
    def get(db: Session, contribution_id: uuid.UUID) -> Contribution | None:
        return db.get(Contribution, contribution_id)

    @staticmethod
    def add(db: Session, contribution: Contribution) -> Contribution:
        db.add(contribution)
        return contribution

    @staticmethod
    def list(
        db: Session,
        *,
        user_id: uuid.UUID | None,
        status: str | None,
        page: int,
        page_size: int,
    ) -> tuple[list[Contribution], int]:
        conditions = []
        if user_id is not None:
            conditions.append(Contribution.user_id == user_id)
        if status is not None:
            conditions.append(Contribution.status == status)
        total = db.scalar(
            select(func.count()).select_from(Contribution).where(*conditions)
        )
        stmt = (
            select(Contribution)
            .where(*conditions)
            .order_by(Contribution.created_at.desc(), Contribution.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(db.scalars(stmt)), int(total or 0)


class ReviewRepository:
    @staticmethod
    def add(db: Session, review: Review) -> Review:
        db.add(review)
        return review
