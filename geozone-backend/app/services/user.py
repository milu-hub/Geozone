"""用户服务：当前用户信息、资料更新、账户注销（接口 3.x，详细设计 7.4）。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.deps import Principal
from app.core.exceptions import InvalidCredentials, NotFound
from app.core.redis import cache_set, jti_blacklist_key
from app.core.security import verify_password
from app.models.user import User
from app.repositories.attachment import AttachmentRepository
from app.repositories.user import RefreshTokenRepository
from app.schemas.user import DeleteAccountRequest, UserMe, UserUpdateRequest
from app.services.avatar import resolve_avatar_url


class UserService:
    @staticmethod
    def get_me(db: Session, user: User) -> UserMe:
        return UserMe(
            id=user.id,
            username=user.username,
            email=user.email,
            nickname=user.nickname,
            avatar_url=resolve_avatar_url(db, user),
            created_at=user.created_at,
        )

    @staticmethod
    def update_me(db: Session, user: User, payload: UserUpdateRequest) -> UserMe:
        if payload.nickname is not None:
            user.nickname = payload.nickname
        if "avatar_attachment_id" in payload.model_fields_set:
            if payload.avatar_attachment_id is None:
                user.avatar_attachment_id = None
            else:
                attachment = AttachmentRepository.get(db, payload.avatar_attachment_id)
                if attachment is None or attachment.owner_id != user.id:
                    raise NotFound("附件不存在")
                user.avatar_attachment_id = attachment.id
        db.commit()
        db.refresh(user)
        return UserService.get_me(db, user)

    @staticmethod
    def delete_me(db: Session, principal: Principal, payload: DeleteAccountRequest) -> None:
        """注销：验密 → 软删用户 + 撤销全部 refresh + 当前 access jti 拉黑（30 天后物理清除）。"""
        user = principal.user
        if not verify_password(payload.password, user.password_hash):
            raise InvalidCredentials("密码错误")

        now = datetime.now(UTC)
        user.deleted_at = now
        RefreshTokenRepository.revoke_all_for_user(db, user.id, now)
        db.commit()

        ttl = int((principal.expires_at - now).total_seconds())
        if ttl > 0:
            cache_set(jti_blacklist_key(principal.jti), "1", ttl)
