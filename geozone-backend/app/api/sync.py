"""离线批量同步路由（接口文档 8.9）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.object import SyncBatchRequest, SyncBatchResponse
from app.services.sync import SyncService

router = APIRouter(
    prefix="/api/v1/sync",
    tags=["sync"],
    dependencies=[Depends(rate_limit_global)],
)


@router.post(
    "/batch",
    response_model=SyncBatchResponse,
    dependencies=[Depends(rate_limit_write)],
)
def sync_batch(
    payload: SyncBatchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncBatchResponse:
    return SyncService.process_batch(db, user, payload)
