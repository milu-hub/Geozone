"""对象类型与字段定义数据访问（接口 7.1~7.4）。"""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models.map import AttributeDefinition, MapObject, ObjectType


class ObjectTypeRepository:
    @staticmethod
    def get(
        db: Session, type_id: uuid.UUID, *, include_deleted: bool = False
    ) -> ObjectType | None:
        stmt = select(ObjectType).where(ObjectType.id == type_id)
        if not include_deleted:
            stmt = stmt.where(ObjectType.deleted_at.is_(None))
        return db.scalar(stmt)

    @staticmethod
    def get_by_code(
        db: Session,
        project_id: uuid.UUID,
        code: str,
        *,
        include_deleted: bool = False,
    ) -> ObjectType | None:
        stmt = select(ObjectType).where(
            ObjectType.project_id == project_id,
            ObjectType.code == code,
        )
        if not include_deleted:
            stmt = stmt.where(ObjectType.deleted_at.is_(None))
        return db.scalar(stmt)

    @staticmethod
    def add(db: Session, object_type: ObjectType) -> ObjectType:
        db.add(object_type)
        return object_type

    @staticmethod
    def list_for_project(db: Session, project_id: uuid.UUID) -> list[ObjectType]:
        rows = db.scalars(
            select(ObjectType)
            .where(ObjectType.project_id == project_id, ObjectType.deleted_at.is_(None))
            .order_by(ObjectType.created_at, ObjectType.id)
        ).all()
        return list(rows)

    @staticmethod
    def list_platform(db: Session) -> list[ObjectType]:
        rows = db.scalars(
            select(ObjectType)
            .where(ObjectType.project_id.is_(None), ObjectType.deleted_at.is_(None))
            .order_by(ObjectType.created_at, ObjectType.id)
        ).all()
        return list(rows)

    @staticmethod
    def has_objects(db: Session, type_id: uuid.UUID) -> bool:
        count = db.scalar(
            select(func.count())
            .select_from(MapObject)
            .where(MapObject.object_type_id == type_id, MapObject.deleted_at.is_(None))
        )
        return bool(count)


class AttributeDefinitionRepository:
    @staticmethod
    def get(
        db: Session, attr_id: uuid.UUID, object_type_id: uuid.UUID
    ) -> AttributeDefinition | None:
        return db.scalar(
            select(AttributeDefinition).where(
                AttributeDefinition.id == attr_id,
                AttributeDefinition.object_type_id == object_type_id,
            )
        )

    @staticmethod
    def add(db: Session, attr: AttributeDefinition) -> AttributeDefinition:
        db.add(attr)
        return attr

    @staticmethod
    def list_for_type(db: Session, object_type_id: uuid.UUID) -> list[AttributeDefinition]:
        rows = db.scalars(
            select(AttributeDefinition)
            .where(AttributeDefinition.object_type_id == object_type_id)
            .order_by(AttributeDefinition.created_at, AttributeDefinition.id)
        ).all()
        return list(rows)

    @staticmethod
    def list_for_types(
        db: Session, type_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, list[AttributeDefinition]]:
        if not type_ids:
            return {}
        rows = db.scalars(
            select(AttributeDefinition)
            .where(AttributeDefinition.object_type_id.in_(type_ids))
            .order_by(AttributeDefinition.created_at, AttributeDefinition.id)
        ).all()
        result: dict[uuid.UUID, list[AttributeDefinition]] = defaultdict(list)
        for attr in rows:
            result[attr.object_type_id].append(attr)
        return dict(result)

    @staticmethod
    def delete_for_type(db: Session, object_type_id: uuid.UUID) -> None:
        db.execute(
            delete(AttributeDefinition).where(
                AttributeDefinition.object_type_id == object_type_id
            )
        )
