"""附件路由（接口文档 14.1~14.3）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.attachment import (
    AttachmentDownloadUrlOut,
    AttachmentOut,
    AttachmentPresignOut,
    AttachmentPresignRequest,
)
from app.services.attachment import AttachmentService

router = APIRouter(tags=["attachments"], dependencies=[Depends(rate_limit_global)])


@router.post(
    "/api/v1/attachments/presign",
    response_model=AttachmentPresignOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def presign_attachment(
    payload: AttachmentPresignRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AttachmentPresignOut:
    return AttachmentService.presign(db, user, payload)


@router.post(
    "/api/v1/attachments/{attachment_id}/confirm",
    response_model=AttachmentOut,
    dependencies=[Depends(rate_limit_write)],
)
def confirm_attachment(
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AttachmentOut:
    return AttachmentService.confirm(db, user, attachment_id)


@router.get(
    "/api/v1/attachments/{attachment_id}/url",
    response_model=AttachmentDownloadUrlOut,
)
def get_attachment_url(
    attachment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AttachmentDownloadUrlOut:
    return AttachmentService.get_download_url(db, user, attachment_id)
