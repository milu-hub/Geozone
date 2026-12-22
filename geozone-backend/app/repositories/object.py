"""地图对象数据访问（Step 4 项目版本/回滚先行使用，对象 CRUD 模块继续扩展此文件）。"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import ObjectStatus
from app.models.map import MapObject


class ObjectRepository:
    @staticmethod
    def get_in_project(
        db: Session,
        project_id: uuid.UUID,
        object_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> MapObject | None:
        stmt = select(MapObject).where(
            MapObject.id == object_id,
            MapObject.project_id == project_id,
            MapObject.deleted_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    @staticmethod
    def published_manifest(db: Session, project_id: uuid.UUID) -> dict[str, int]:
        """项目当前 published 对象集 → {object_id: version}（详细设计 5.8）。"""
        rows = db.execute(
            select(MapObject.id, MapObject.version).where(
                MapObject.project_id == project_id,
                MapObject.deleted_at.is_(None),
                MapObject.status == ObjectStatus.PUBLISHED.value,
            )
        ).all()
        return {str(object_id): int(version) for object_id, version in rows}
