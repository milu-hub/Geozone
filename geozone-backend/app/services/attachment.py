"""附件服务：预签名直传、上传确认、下载 URL 与资源权限（接口 14.1~14.3、详细设计 5.7）。

上传：presign 校验 MIME 白名单与大小（≤20MB）→ 生成 file_key + 预签名 PUT URL（15min）并落附件元数据；
确认：属主 POST confirm → HEAD 对象存储校验存在与大小；
下载：属主或引用该附件的资源（楼层底图 / 对象自定义字段）对当前用户可 view 才发放预签名 GET URL（10min）。
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.exceptions import (
    FileTooLarge,
    Forbidden,
    MimeNotAllowed,
    NotFound,
    ResourceUnavailable,
    UploadNotFound,
    ValidationFailed,
)
from app.core.storage import presigned_get_url, presigned_put_url, stat_object_size
from app.models.attachment import Attachment
from app.models.base import new_uuid
from app.models.user import User
from app.repositories.attachment import AttachmentRepository
from app.repositories.object import ObjectRepository
from app.schemas.attachment import (
    AttachmentDownloadUrlOut,
    AttachmentOut,
    AttachmentPresignOut,
    AttachmentPresignRequest,
)
from app.services.permission import PermissionService

logger = logging.getLogger("geozone.attachment")

ALLOWED_MIMES = frozenset(
    {
        "image/jpeg",
        "image/png",
        "image/webp",
        "application/pdf",
        "application/geo+json",
        "application/gpx+xml",
    }
)
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
UPLOAD_URL_TTL_SECONDS = 900
DOWNLOAD_URL_TTL_SECONDS = 600


def _sanitize_filename(raw: str) -> str:
    """原始文件名：去首尾空白，拒绝路径分隔符/控制字符/`.`/`..`（避免对象键越界）。"""
    filename = raw.strip()
    if not filename:
        raise ValidationFailed("filename 不能为空")
    if filename in (".", "..") or "/" in filename or "\\" in filename:
        raise ValidationFailed("filename 不能包含路径分隔符")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in filename):
        raise ValidationFailed("filename 不能包含控制字符")
    if len(filename) > 255:
        raise ValidationFailed("filename 过长（≤255）")
    return filename


def _normalize_mime(raw: str) -> str:
    normalized = raw.split(";", 1)[0].strip().lower()
    if normalized not in ALLOWED_MIMES:
        raise MimeNotAllowed(
            "文件类型不在白名单内",
            details={"mime": raw, "allowed": sorted(ALLOWED_MIMES)},
        )
    return normalized


def _attachment_out(attachment: Attachment) -> AttachmentOut:
    return AttachmentOut(
        id=attachment.id,
        kind=attachment.kind,
        filename=attachment.filename,
        mime=attachment.mime,
        size_bytes=attachment.size_bytes,
        width=attachment.width,
        height=attachment.height,
        checksum=attachment.checksum,
        created_at=attachment.created_at,
    )


def _has_resource_view(db: Session, user: User, attachment_id: uuid.UUID) -> bool:
    """附件被楼层底图或对象自定义字段引用时，按引用资源的 view 权限放行（详细设计 5.7）。"""
    for floor in AttachmentRepository.list_floors_by_base_attachment(db, attachment_id):
        building = ObjectRepository.get(db, floor.building_id)
        if building is not None and PermissionService.object_role(db, building, user) is not None:
            return True
    for obj in AttachmentRepository.list_objects_referencing(db, attachment_id):
        if PermissionService.object_role(db, obj, user) is not None:
            return True
    return False


class AttachmentService:
    @staticmethod
    def presign(
        db: Session, user: User, payload: AttachmentPresignRequest
    ) -> AttachmentPresignOut:
        filename = _sanitize_filename(payload.filename)
        mime = _normalize_mime(payload.mime)
        if payload.size_bytes > MAX_ATTACHMENT_BYTES:
            raise FileTooLarge(
                "文件超出大小限制（≤20MB）",
                details={"max_bytes": MAX_ATTACHMENT_BYTES, "size_bytes": payload.size_bytes},
            )
        attachment_id = new_uuid()
        year = datetime.now(UTC).year
        file_key = f"attachments/{year:04d}/{attachment_id}/{filename}"
        try:
            upload_url = presigned_put_url(file_key, UPLOAD_URL_TTL_SECONDS)
        except Exception as exc:  # noqa: BLE001 - 对象存储故障统一 503
            logger.warning("附件上传预签名失败 attachment=%s: %s", attachment_id, exc)
            raise ResourceUnavailable("对象存储暂不可用") from exc

        attachment = Attachment(
            id=attachment_id,
            owner_id=user.id,
            kind=payload.kind,
            file_key=file_key,
            filename=filename,
            mime=mime,
            size_bytes=payload.size_bytes,
        )
        AttachmentRepository.add(db, attachment)
        db.commit()
        db.refresh(attachment)
        return AttachmentPresignOut(
            attachment_id=attachment.id,
            upload_url=upload_url,
            expires_in=UPLOAD_URL_TTL_SECONDS,
        )

    @staticmethod
    def confirm(db: Session, user: User, attachment_id: uuid.UUID) -> AttachmentOut:
        attachment = AttachmentRepository.get(db, attachment_id)
        if attachment is None:
            raise NotFound("附件不存在")
        if attachment.owner_id != user.id:
            raise Forbidden("仅附件上传者可确认上传")
        try:
            actual_size = stat_object_size(attachment.file_key)
        except Exception as exc:  # noqa: BLE001 - 对象存储故障统一 503
            logger.warning("附件确认 HEAD 失败 attachment=%s: %s", attachment_id, exc)
            raise ResourceUnavailable("对象存储暂不可用") from exc
        if actual_size is None:
            raise UploadNotFound("对象存储中未找到上传文件")
        if actual_size != attachment.size_bytes:
            raise UploadNotFound(
                "上传文件大小与声明不一致",
                details={"expected": attachment.size_bytes, "actual": actual_size},
            )
        return _attachment_out(attachment)

    @staticmethod
    def get_download_url(
        db: Session, user: User, attachment_id: uuid.UUID
    ) -> AttachmentDownloadUrlOut:
        attachment = AttachmentRepository.get(db, attachment_id)
        if attachment is None:
            raise NotFound("附件不存在")
        if attachment.owner_id != user.id and not _has_resource_view(
            db, user, attachment.id
        ):
            raise Forbidden("无权访问该附件")
        try:
            download_url = presigned_get_url(attachment.file_key, DOWNLOAD_URL_TTL_SECONDS)
        except Exception as exc:  # noqa: BLE001 - 对象存储故障统一 503
            logger.warning("附件下载预签名失败 attachment=%s: %s", attachment_id, exc)
            raise ResourceUnavailable("对象存储暂不可用") from exc
        return AttachmentDownloadUrlOut(
            download_url=download_url, expires_in=DOWNLOAD_URL_TTL_SECONDS
        )
