"""用户/平台模板数据访问（接口 7.5~7.7）。"""

from __future__ import annotations

import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.map import MapTemplate


class TemplateRepository:
    @staticmethod
    def get(db: Session, template_id: uuid.UUID) -> MapTemplate | None:
        return db.get(MapTemplate, template_id)

    @staticmethod
    def add(db: Session, template: MapTemplate) -> MapTemplate:
        db.add(template)
        return template

    @staticmethod
    def delete(db: Session, template: MapTemplate) -> None:
        db.delete(template)

    @staticmethod
    def list_available(db: Session, workspace_ids: list[uuid.UUID]) -> list[MapTemplate]:
        """平台模板 + 给定空间内的模板。"""
        conditions = [MapTemplate.workspace_id.is_(None)]
        if workspace_ids:
            conditions.append(MapTemplate.workspace_id.in_(workspace_ids))
        rows = db.scalars(
            select(MapTemplate)
            .where(or_(*conditions))
            .order_by(MapTemplate.created_at.desc(), MapTemplate.id.desc())
        ).all()
        return list(rows)
