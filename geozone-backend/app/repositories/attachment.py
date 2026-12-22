"""附件数据访问（接口 14.x、详细设计 3.3.5）。"""

from __future__ import annotations

import uuid

from sqlalchemy import Text, func, select
from sqlalchemy.orm import Session

from app.models.attachment import Attachment
from app.models.indoor import Floor
from app.models.map import MapObject


class AttachmentRepository:
    @staticmethod
    def get(db: Session, attachment_id: uuid.UUID) -> Attachment | None:
        return db.scalar(
            select(Attachment).where(
                Attachment.id == attachment_id,
                Attachment.deleted_at.is_(None),
            )
        )

    @staticmethod
    def add(db: Session, attachment: Attachment) -> Attachment:
        db.add(attachment)
        return attachment

    @staticmethod
    def list_floors_by_base_attachment(
        db: Session, attachment_id: uuid.UUID
    ) -> list[Floor]:
        """引用该附件作为参考底图的未删除楼层。"""
        rows = db.scalars(
            select(Floor).where(
                Floor.base_attachment_id == attachment_id,
                Floor.deleted_at.is_(None),
            )
        ).all()
        return list(rows)

    @staticmethod
    def list_objects_referencing(
        db: Session, attachment_id: uuid.UUID, *, limit: int = 50
    ) -> list[MapObject]:
        """自定义字段中引用该附件 ID（image/file 字段）的未删除对象。"""
        needle = str(attachment_id)
        rows = db.scalars(
            select(MapObject)
            .where(
                MapObject.deleted_at.is_(None),
                func.cast(MapObject.custom_attributes, Text).like(f"%{needle}%"),
            )
            .limit(limit)
        ).all()
        return list(rows)
