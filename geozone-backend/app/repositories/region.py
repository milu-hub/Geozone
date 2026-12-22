"""区域数据访问（接口 5.1~5.4）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.map import MapObject, Region


class RegionRepository:
    @staticmethod
    def get(db: Session, region_id: uuid.UUID) -> Region | None:
        return db.scalar(
            select(Region).where(Region.id == region_id, Region.deleted_at.is_(None))
        )

    @staticmethod
    def get_in_project(
        db: Session, project_id: uuid.UUID, region_id: uuid.UUID
    ) -> Region | None:
        return db.scalar(
            select(Region).where(
                Region.id == region_id,
                Region.project_id == project_id,
                Region.deleted_at.is_(None),
            )
        )

    @staticmethod
    def add(db: Session, region: Region) -> Region:
        db.add(region)
        return region

    @staticmethod
    def list_for_project(db: Session, project_id: uuid.UUID) -> list[Region]:
        rows = db.scalars(
            select(Region)
            .where(Region.project_id == project_id, Region.deleted_at.is_(None))
            .order_by(Region.created_at, Region.id)
        ).all()
        return list(rows)

    @staticmethod
    def has_children(db: Session, region_id: uuid.UUID) -> bool:
        count = db.scalar(
            select(func.count())
            .select_from(Region)
            .where(Region.parent_id == region_id, Region.deleted_at.is_(None))
        )
        return bool(count)

    @staticmethod
    def has_objects(db: Session, region_id: uuid.UUID) -> bool:
        count = db.scalar(
            select(func.count())
            .select_from(MapObject)
            .where(MapObject.region_id == region_id, MapObject.deleted_at.is_(None))
        )
        return bool(count)
