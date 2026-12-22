"""导入导出数据访问（接口 15.x）。"""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.attachment import Attachment
from app.models.indoor import Connector, Floor
from app.models.map import MapObject, ObjectType, Region


class ImportExportRepository:
    @staticmethod
    def region_subtree_ids(
        db: Session, project_id: uuid.UUID, root_id: uuid.UUID
    ) -> list[uuid.UUID]:
        """区域及其全部子孙区域 ID（用于按区域导出）。"""
        rows = db.execute(
            select(Region.id, Region.parent_id).where(
                Region.project_id == project_id, Region.deleted_at.is_(None)
            )
        ).all()
        children: dict[uuid.UUID | None, list[uuid.UUID]] = defaultdict(list)
        for region_id, parent_id in rows:
            children[parent_id].append(region_id)
        result: list[uuid.UUID] = []
        stack: list[uuid.UUID] = [root_id]
        seen: set[uuid.UUID] = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            result.append(current)
            stack.extend(children.get(current, []))
        return result

    @staticmethod
    def list_export_objects(
        db: Session, project_id: uuid.UUID, region_id: uuid.UUID | None = None
    ) -> list[MapObject]:
        stmt = select(MapObject).where(
            MapObject.project_id == project_id, MapObject.deleted_at.is_(None)
        )
        if region_id is not None:
            subtree = ImportExportRepository.region_subtree_ids(db, project_id, region_id)
            region_geom = select(Region.geom).where(Region.id == region_id).scalar_subquery()
            stmt = stmt.where(
                or_(
                    MapObject.region_id.in_(subtree),
                    func.ST_Intersects(MapObject.geom, region_geom),
                )
            )
        return list(db.scalars(stmt.order_by(MapObject.created_at, MapObject.id)).all())

    @staticmethod
    def object_types_by_ids(
        db: Session, ids: set[uuid.UUID]
    ) -> dict[uuid.UUID, ObjectType]:
        if not ids:
            return {}
        rows = db.scalars(select(ObjectType).where(ObjectType.id.in_(ids))).all()
        return {row.id: row for row in rows}

    @staticmethod
    def list_floors_for_buildings(
        db: Session, building_ids: list[uuid.UUID]
    ) -> list[Floor]:
        if not building_ids:
            return []
        rows = db.scalars(
            select(Floor)
            .where(Floor.building_id.in_(building_ids), Floor.deleted_at.is_(None))
            .order_by(Floor.building_id, Floor.level_index, Floor.id)
        ).all()
        return list(rows)

    @staticmethod
    def list_connectors(
        db: Session,
        building_ids: list[uuid.UUID],
        object_ids: list[uuid.UUID],
    ) -> list[tuple[Connector, MapObject]]:
        if not building_ids and not object_ids:
            return []
        conditions = []
        if building_ids:
            conditions.append(Connector.building_id.in_(building_ids))
        if object_ids:
            conditions.append(Connector.object_id.in_(object_ids))
        rows = db.execute(
            select(Connector, MapObject)
            .join(MapObject, MapObject.id == Connector.object_id)
            .where(MapObject.deleted_at.is_(None), or_(*conditions))
            .order_by(Connector.object_id)
        ).all()
        return [(row[0], row[1]) for row in rows]

    @staticmethod
    def attachments_by_ids(db: Session, ids: set[uuid.UUID]) -> list[Attachment]:
        if not ids:
            return []
        rows = db.scalars(
            select(Attachment)
            .where(Attachment.id.in_(ids), Attachment.deleted_at.is_(None))
            .order_by(Attachment.created_at, Attachment.id)
        ).all()
        return list(rows)
