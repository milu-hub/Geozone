"""地图对象数据访问（接口 8.x）。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.indoor import Building, Floor
from app.models.map import MapObject, ObjectType


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass(frozen=True)
class ChunkFilter:
    bbox: tuple[float, float, float, float] | None = None
    floor_id: uuid.UUID | None = None
    type_value: str | None = None
    layer_id: uuid.UUID | None = None
    region_id: uuid.UUID | None = None
    q: str | None = None
    updated_since: datetime | None = None
    extra_condition: Any = None


def _conditions(project_id: uuid.UUID, flt: ChunkFilter) -> list[Any]:
    conditions: list[Any] = [
        MapObject.project_id == project_id,
        MapObject.deleted_at.is_(None),
    ]
    if flt.bbox is not None:
        min_lng, min_lat, max_lng, max_lat = flt.bbox
        envelope = func.ST_MakeEnvelope(min_lng, min_lat, max_lng, max_lat, 4326)
        conditions.append(func.ST_Intersects(MapObject.geom, envelope))
    if flt.floor_id is not None:
        conditions.append(MapObject.floor_id == flt.floor_id)
    if flt.type_value:
        try:
            type_id = uuid.UUID(flt.type_value)
        except ValueError:
            conditions.append(
                MapObject.object_type_id.in_(
                    select(ObjectType.id).where(ObjectType.code == flt.type_value)
                )
            )
        else:
            conditions.append(MapObject.object_type_id == type_id)
    if flt.layer_id is not None:
        conditions.append(MapObject.layer_id == flt.layer_id)
    if flt.region_id is not None:
        conditions.append(MapObject.region_id == flt.region_id)
    if flt.q:
        conditions.append(MapObject.name.ilike(f"%{_escape_like(flt.q)}%", escape="\\"))
    if flt.updated_since is not None:
        conditions.append(MapObject.updated_at > flt.updated_since)
    if flt.extra_condition is not None:
        conditions.append(flt.extra_condition)
    return conditions


class ObjectRepository:
    @staticmethod
    def get(
        db: Session,
        object_id: uuid.UUID,
        *,
        include_deleted: bool = False,
        for_update: bool = False,
    ) -> MapObject | None:
        stmt = select(MapObject).where(MapObject.id == object_id)
        if not include_deleted:
            stmt = stmt.where(MapObject.deleted_at.is_(None))
        if for_update:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return db.scalar(stmt)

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
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return db.scalar(stmt)

    @staticmethod
    def add(db: Session, obj: MapObject) -> MapObject:
        db.add(obj)
        return obj

    @staticmethod
    def published_manifest(db: Session, project_id: uuid.UUID) -> dict[str, int]:
        """项目当前 published 对象集 → {object_id: version}（详细设计 5.8）。"""
        rows = db.execute(
            select(MapObject.id, MapObject.version).where(
                MapObject.project_id == project_id,
                MapObject.deleted_at.is_(None),
                MapObject.status == "published",
            )
        ).all()
        return {str(object_id): int(version) for object_id, version in rows}

    @staticmethod
    def get_floor_in_project(
        db: Session, floor_id: uuid.UUID, project_id: uuid.UUID
    ) -> Floor | None:
        """楼层必须存在、未删除且所属建筑位于该项目。"""
        return db.scalar(
            select(Floor)
            .join(Building, Building.object_id == Floor.building_id)
            .join(MapObject, MapObject.id == Building.object_id)
            .where(
                Floor.id == floor_id,
                Floor.deleted_at.is_(None),
                MapObject.project_id == project_id,
                MapObject.deleted_at.is_(None),
            )
        )

    @staticmethod
    def list_chunk(
        db: Session,
        project_id: uuid.UUID,
        flt: ChunkFilter,
        *,
        page: int,
        page_size: int,
    ) -> tuple[list[MapObject], int]:
        conditions = _conditions(project_id, flt)
        total = int(db.scalar(select(func.count()).select_from(MapObject).where(*conditions)) or 0)
        rows = db.scalars(
            select(MapObject)
            .where(*conditions)
            .order_by(MapObject.updated_at.desc(), MapObject.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def chunk_stats(
        db: Session, project_id: uuid.UUID, flt: ChunkFilter
    ) -> tuple[int, int | None, datetime | None]:
        conditions = _conditions(project_id, flt)
        row = db.execute(
            select(
                func.count(),
                func.max(MapObject.version),
                func.max(MapObject.updated_at),
            )
            .select_from(MapObject)
            .where(*conditions)
        ).one()
        total = int(row[0] or 0)
        max_version = int(row[1]) if row[1] is not None else None
        return total, max_version, row[2]
