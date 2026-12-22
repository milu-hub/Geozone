"""附件数据访问（Step 3 头像校验用；完整附件模块后续补齐）。"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.attachment import Attachment


class AttachmentRepository:
    @staticmethod
    def get(db: Session, attachment_id: uuid.UUID) -> Attachment | None:
        return db.scalar(
            select(Attachment).where(
                Attachment.id == attachment_id,
                Attachment.deleted_at.is_(None),
            )
        )
