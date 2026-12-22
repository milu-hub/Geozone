"""对象编辑锁路由（接口文档 8.8）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Body, Depends, Header, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.core.exceptions import ValidationFailed
from app.models.user import User
from app.schemas.object import LockOut, LockRefreshOut, LockTokenRequest
from app.services.object_lock import ObjectLockService

router = APIRouter(tags=["object-locks"], dependencies=[Depends(rate_limit_global)])


def _resolve_lock_token(
    x_lock_token: str | None, payload: LockTokenRequest | None
) -> str:
    token = x_lock_token or (payload.lock_token if payload else None)
    if not token:
        raise ValidationFailed("缺少 lock_token（请通过 X-Lock-Token 头或请求体提供）")
    return token


@router.post(
    "/api/v1/objects/{object_id}/lock",
    response_model=LockOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def acquire_lock(
    object_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LockOut:
    token, expires_in = ObjectLockService.acquire(db, user, object_id)
    return LockOut(lock_token=token, expires_in=expires_in)


@router.put(
    "/api/v1/objects/{object_id}/lock",
    response_model=LockRefreshOut,
    dependencies=[Depends(rate_limit_write)],
)
def refresh_lock(
    object_id: uuid.UUID,
    x_lock_token: str | None = Header(None, alias="X-Lock-Token"),
    payload: LockTokenRequest | None = Body(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LockRefreshOut:
    token = _resolve_lock_token(x_lock_token, payload)
    expires_in = ObjectLockService.refresh(db, user, object_id, token)
    return LockRefreshOut(expires_in=expires_in)


@router.delete(
    "/api/v1/objects/{object_id}/lock",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def release_lock(
    object_id: uuid.UUID,
    x_lock_token: str | None = Header(None, alias="X-Lock-Token"),
    payload: LockTokenRequest | None = Body(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    token = _resolve_lock_token(x_lock_token, payload)
    ObjectLockService.release(db, user, object_id, token)
    return Response(status_code=204)
