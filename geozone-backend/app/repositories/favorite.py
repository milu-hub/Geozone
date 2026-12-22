"""收藏数据访问（多态 target_type/target_id，表 favorites）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.user import Favorite


class FavoriteRepository:
    @staticmethod
    def get(
        db: Session,
        user_id: uuid.UUID,
        target_type: str,
        target_id: uuid.UUID,
    ) -> Favorite | None:
        return db.get(Favorite, (user_id, target_type, target_id))

    @staticmethod
    def list_for_user(
        db: Session,
        user_id: uuid.UUID,
        target_type: str | None,
        *,
        page: int,
        page_size: int,
    ) -> tuple[list[Favorite], int]:
        conditions = [Favorite.user_id == user_id]
        if target_type:
            conditions.append(Favorite.target_type == target_type)
        total = int(
            db.scalar(select(func.count()).select_from(Favorite).where(*conditions)) or 0
        )
        rows = db.scalars(
            select(Favorite)
            .where(*conditions)
            .order_by(
                Favorite.created_at.desc(),
                Favorite.target_type,
                Favorite.target_id,
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def add(db: Session, favorite: Favorite) -> Favorite:
        db.add(favorite)
        return favorite

    @staticmethod
    def delete(db: Session, favorite: Favorite) -> None:
        db.delete(favorite)
