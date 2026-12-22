"""离线批量同步（接口 8.9，详细设计 5.4 / 6.1）。

- client_op_id 使用 Redis SET NX EX 24h 去重，命中返回 status=duplicate。
- 逐条操作各自提交/回滚：create/update/delete 复用 ObjectService；
  base_version 不匹配返回 conflict + server_object；校验/权限失败返回 failed + error。
- 离线同步不持编辑锁，回线走版本冲突检测。
"""

from __future__ import annotations

import logging

from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ObjectVersionConflict, ResourceUnavailable
from app.core.redis import get_redis_client, idempotency_key
from app.models.user import User
from app.repositories.object import ObjectRepository
from app.schemas.object import (
    ObjectCreateRequest,
    ObjectOut,
    ObjectUpdateFields,
    ObjectUpdateRequest,
    SyncBatchRequest,
    SyncBatchResponse,
    SyncCreatePayload,
    SyncOperation,
    SyncResult,
)
from app.services.object import ObjectService

logger = logging.getLogger("geozone.sync")

_SYNC_IDEMPOTENCY_TTL = 24 * 3600


def _first_error(exc: ValidationError) -> str:
    errors = exc.errors()
    if errors:
        return str(errors[0].get("msg", "请求体校验失败"))
    return "请求体校验失败"


class SyncService:
    @staticmethod
    def process_batch(db: Session, user: User, payload: SyncBatchRequest) -> SyncBatchResponse:
        results = [SyncService._process_one(db, user, op) for op in payload.operations]
        return SyncBatchResponse(results=results)

    @staticmethod
    def _failed(op: SyncOperation, code: str, message: str) -> SyncResult:
        return SyncResult(
            client_op_id=op.client_op_id,
            status="failed",
            error={"code": code, "message": message},
        )

    @staticmethod
    def _release_key(key: str) -> None:
        try:
            get_redis_client().delete(key)
        except RedisError:
            pass

    @staticmethod
    def _process_one(db: Session, user: User, op: SyncOperation) -> SyncResult:
        key = idempotency_key(op.client_op_id)
        try:
            acquired = bool(
                get_redis_client().set(
                    key, str(user.id), nx=True, ex=_SYNC_IDEMPOTENCY_TTL
                )
            )
        except RedisError as exc:
            raise ResourceUnavailable("幂等去重服务暂不可用") from exc
        if not acquired:
            return SyncResult(client_op_id=op.client_op_id, status="duplicate")

        try:
            if op.action == "create":
                if op.payload is None:
                    SyncService._release_key(key)
                    return SyncService._failed(op, "VALIDATION_ERROR", "create 操作需要 payload")
                try:
                    create_payload = SyncCreatePayload.model_validate(op.payload)
                except ValidationError as exc:
                    SyncService._release_key(key)
                    return SyncService._failed(
                        op, "VALIDATION_ERROR", f"payload 校验失败: {_first_error(exc)}"
                    )
                if op.object_id is not None:
                    existing = ObjectRepository.get(db, op.object_id)
                    if existing is not None:
                        try:
                            server_obj: ObjectOut | None = ObjectService.get_object(
                                db, user, op.object_id
                            )[0]
                        except AppError:
                            server_obj = None
                        return SyncResult(
                            client_op_id=op.client_op_id,
                            status="conflict",
                            server_object=server_obj,
                        )
                fields = create_payload.model_dump(exclude={"project_id"})
                out = ObjectService.create_object(
                    db,
                    user,
                    create_payload.project_id,
                    ObjectCreateRequest.model_validate(fields),
                    preset_id=op.object_id,
                )
                return SyncResult(
                    client_op_id=op.client_op_id,
                    status="applied",
                    object_id=out.id,
                    new_version=out.version,
                )

            if op.action == "update":
                if op.object_id is None or op.base_version is None or op.payload is None:
                    SyncService._release_key(key)
                    return SyncService._failed(
                        op, "VALIDATION_ERROR", "update 操作需要 object_id、base_version 与 payload"
                    )
                try:
                    fields_model = ObjectUpdateFields.model_validate(op.payload)
                except ValidationError as exc:
                    SyncService._release_key(key)
                    return SyncService._failed(
                        op, "VALIDATION_ERROR", f"payload 校验失败: {_first_error(exc)}"
                    )
                req = ObjectUpdateRequest(
                    **fields_model.model_dump(exclude_unset=True),
                    expected_version=op.base_version,
                )
                out = ObjectService.update_object(
                    db, user, op.object_id, req, skip_lock_check=True
                )
                return SyncResult(
                    client_op_id=op.client_op_id,
                    status="applied",
                    object_id=out.id,
                    new_version=out.version,
                )

            # delete
            if op.object_id is None:
                SyncService._release_key(key)
                return SyncService._failed(op, "VALIDATION_ERROR", "delete 操作需要 object_id")
            latest, _ = ObjectService.get_object(db, user, op.object_id)
            if op.base_version is not None and latest.version != op.base_version:
                return SyncResult(
                    client_op_id=op.client_op_id,
                    status="conflict",
                    server_object=latest,
                )
            ObjectService.delete_object(db, user, op.object_id, skip_lock_check=True)
            return SyncResult(
                client_op_id=op.client_op_id,
                status="applied",
                object_id=op.object_id,
                new_version=None,
            )
        except ObjectVersionConflict as exc:
            db.rollback()
            details = exc.details or {}
            server_raw = details.get("latest_object")
            server_obj = None
            if isinstance(server_raw, dict):
                try:
                    server_obj = ObjectOut.model_validate(server_raw)
                except ValidationError:
                    server_obj = None
            return SyncResult(
                client_op_id=op.client_op_id,
                status="conflict",
                server_object=server_obj,
            )
        except AppError as exc:
            db.rollback()
            SyncService._release_key(key)
            return SyncService._failed(op, exc.code, exc.message)
        except Exception:  # noqa: BLE001 - 单条失败不影响批次其余操作
            db.rollback()
            logger.exception("sync op failed client_op_id=%s", op.client_op_id)
            SyncService._release_key(key)
            return SyncService._failed(op, "INTERNAL_ERROR", "服务内部错误")
