"""图层数据访问（接口 6.1~6.5）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.map import MapLayer, MapObject


class LayerRepository:
    @staticmethod
    def get(db: Session, layer_id: uuid.UUID) -> MapLayer | None:
        return db.scalar(
            select(MapLayer).where(MapLayer.id == layer_id, MapLayer.deleted_at.is_(None))
        )

    @staticmethod
    def get_in_project(
        db: Session, project_id: uuid.UUID, layer_id: uuid.UUID
    ) -> MapLayer | None:
        return db.scalar(
            select(MapLayer).where(
                MapLayer.id == layer_id,
                MapLayer.project_id == project_id,
                MapLayer.deleted_at.is_(None),
            )
        )

    @staticmethod
    def add(db: Session, layer: MapLayer) -> MapLayer:
        db.add(layer)
        return layer

    @staticmethod
    def list_for_project(
        db: Session, project_id: uuid.UUID, *, for_update: bool = False
    ) -> list[MapLayer]:
        stmt = (
            select(MapLayer)
            .where(MapLayer.project_id == project_id, MapLayer.deleted_at.is_(None))
            .order_by(MapLayer.order_index, MapLayer.id)
        )
        if for_update:
            # 锁定项目全部图层并强制刷新身份映射，保证基于最新顺序/版本重排
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return list(db.scalars(stmt))

    @staticmethod
    def next_order_index(db: Session, project_id: uuid.UUID) -> int:
        value = db.scalar(
            select(func.max(MapLayer.order_index)).where(
                MapLayer.project_id == project_id, MapLayer.deleted_at.is_(None)
            )
        )
        return int(value) + 1 if value is not None else 0

    @staticmethod
    def has_objects(db: Session, layer_id: uuid.UUID) -> bool:
        count = db.scalar(
            select(func.count())
            .select_from(MapObject)
            .where(MapObject.layer_id == layer_id, MapObject.deleted_at.is_(None))
        )
        return bool(count)
