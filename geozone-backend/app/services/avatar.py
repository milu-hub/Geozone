"""头像 URL 解析：avatar_attachment_id → 短时效预签名下载 URL。"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.core.storage import presigned_get_url
from app.models.user import User
from app.repositories.attachment import AttachmentRepository

logger = logging.getLogger("geozone.avatar")

AVATAR_URL_TTL_SECONDS = 600


def resolve_avatar_url(db: Session, user: User) -> str | None:
    """头像以预签名 URL 下发（10 分钟有效）；生成失败不影响登录/用户信息返回。"""
    if not user.avatar_attachment_id:
        return None
    attachment = AttachmentRepository.get(db, user.avatar_attachment_id)
    if attachment is None:
        return None
    try:
        return presigned_get_url(attachment.file_key, AVATAR_URL_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001 - 头像 URL 失败不应阻塞主流程
        logger.warning("avatar presign failed user=%s: %s", user.id, exc)
        return None
