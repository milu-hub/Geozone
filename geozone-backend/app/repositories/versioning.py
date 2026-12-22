"""对象版本快照与审计日志数据访问（详细设计 3.3.4）。"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.models.governance import EditLog, ObjectVersion


class ObjectVersionRepository:
    @staticmethod
    def get(
        db: Session, object_id: uuid.UUID, version: int
    ) -> ObjectVersion | None:
        return db.get(ObjectVersion, (object_id, version))

    @staticmethod
    def add(db: Session, snapshot: ObjectVersion) -> ObjectVersion:
        db.add(snapshot)
        return snapshot


class EditLogRepository:
    @staticmethod
    def add(db: Session, log: EditLog) -> EditLog:
        db.add(log)
        return log
