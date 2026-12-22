"""认证服务：注册 / 登录 / 刷新轮换与重放检测 / 登出（接口 2.x，详细设计 5.1）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import Principal
from app.core.exceptions import (
    AccountLocked,
    EmailTaken,
    Forbidden,
    InvalidCredentials,
    RefreshTokenInvalid,
    RefreshTokenReused,
    UsernameTaken,
)
from app.core.redis import (
    cache_delete,
    cache_get,
    cache_incr,
    cache_set,
    jti_blacklist_key,
    login_fail_key,
)
from app.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)
from app.models.enums import UserStatus, WorkspaceType
from app.models.user import RefreshToken, User, Workspace
from app.repositories.user import RefreshTokenRepository, UserRepository
from app.repositories.workspace import WorkspaceRepository
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserBrief,
)
from app.services.avatar import resolve_avatar_url

_MAX_LOGIN_FAILURES = 5
_LOCK_SECONDS = 10 * 60


def _personal_workspace_name(nickname: str) -> str:
    return f"{nickname}的空间"[:64]


def _parse_failures(raw: str | None) -> int:
    try:
        return int(raw) if raw else 0
    except ValueError:
        return 0


def _issue_tokens(
    db: Session,
    user: User,
    *,
    device_info: str | None = None,
) -> TokenResponse:
    """签发 Access JWT + 新的 Refresh Token（Refresh 哈希入库，由调用方提交事务）。"""
    settings = get_settings()
    now = datetime.now(UTC)
    raw_refresh, token_hash = generate_refresh_token()
    RefreshTokenRepository.add(
        db,
        RefreshToken(
            user_id=user.id,
            token_hash=token_hash,
            device_info=device_info[:255] if device_info else None,
            expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        ),
    )
    return TokenResponse(
        access_token=create_access_token(str(user.id)),
        expires_in=settings.access_token_ttl_minutes * 60,
        refresh_token=raw_refresh,
        user=UserBrief(
            id=user.id,
            username=user.username,
            nickname=user.nickname,
            avatar_url=resolve_avatar_url(db, user),
        ),
    )


class AuthService:
    @staticmethod
    def register(
        db: Session,
        payload: RegisterRequest,
        *,
        device_info: str | None = None,
    ) -> TokenResponse:
        """注册即登录：建用户 + 个人工作空间 + 首对令牌（单事务）。"""
        validate_password_strength(payload.password)
        if UserRepository.get_by_username(db, payload.username) is not None:
            raise UsernameTaken()
        if UserRepository.get_by_email(db, payload.email) is not None:
            raise EmailTaken()

        user = User(
            username=payload.username,
            email=payload.email,
            password_hash=hash_password(payload.password),
            nickname=payload.nickname,
        )
        db.add(user)
        try:
            db.flush()  # 触发唯一约束并生成 user.id
        except IntegrityError as exc:
            db.rollback()
            constraint = str(getattr(exc, "orig", exc))
            if "uq_users_username" in constraint:
                raise UsernameTaken() from exc
            if "uq_users_email" in constraint:
                raise EmailTaken() from exc
            raise

        WorkspaceRepository.add(
            db,
            Workspace(
                name=_personal_workspace_name(payload.nickname),
                type=WorkspaceType.PERSONAL.value,
                owner_id=user.id,
            ),
        )
        result = _issue_tokens(db, user, device_info=device_info)
        db.commit()
        return result

    @staticmethod
    def login(
        db: Session,
        payload: LoginRequest,
        *,
        device_info: str | None = None,
    ) -> TokenResponse:
        """登录：连续失败 5 次锁定 10 分钟（Redis 计数），成功清空计数。"""
        login_id = payload.username_or_email.strip()
        fail_key = login_fail_key(login_id.lower())

        if _parse_failures(cache_get(fail_key)) >= _MAX_LOGIN_FAILURES:
            raise AccountLocked(headers={"Retry-After": str(_LOCK_SECONDS)})

        user = UserRepository.get_by_login(db, login_id)
        if user is None or not verify_password(payload.password, user.password_hash):
            count = cache_incr(fail_key, _LOCK_SECONDS)
            if count is not None and count >= _MAX_LOGIN_FAILURES:
                raise AccountLocked(headers={"Retry-After": str(_LOCK_SECONDS)})
            raise InvalidCredentials()

        if user.status != UserStatus.ACTIVE.value:
            raise Forbidden("账号已被停用")

        cache_delete(fail_key)
        result = _issue_tokens(db, user, device_info=device_info)
        db.commit()
        return result

    @staticmethod
    def refresh(db: Session, payload: RefreshRequest) -> TokenResponse:
        """刷新轮换：旧 token 撤销后签发新对；已撤销 token 再次出现判定泄漏并撤销全家桶。"""
        token_hash = hash_token(payload.refresh_token.strip())
        row = RefreshTokenRepository.get_by_hash_for_update(db, token_hash)
        now = datetime.now(UTC)

        if row is None:
            raise RefreshTokenInvalid()

        if row.revoked_at is not None:
            # 重放检测：撤销该用户全部 refresh，强制重新登录（详细设计 5.1）
            RefreshTokenRepository.revoke_all_for_user(db, row.user_id, now)
            db.commit()
            raise RefreshTokenReused()

        if row.expires_at <= now:
            raise RefreshTokenInvalid()

        user = UserRepository.get(db, row.user_id)
        if user is None or user.status != UserStatus.ACTIVE.value:
            raise RefreshTokenInvalid()

        RefreshTokenRepository.revoke(row, now)
        result = _issue_tokens(db, user, device_info=row.device_info)
        db.commit()
        return result

    @staticmethod
    def logout(db: Session, principal: Principal, refresh_token: str) -> None:
        """登出：撤销当前 refresh（仅限本人 token）+ 当前 access jti 入黑名单至过期。"""
        row = RefreshTokenRepository.get_by_hash(db, hash_token(refresh_token.strip()))
        if row is not None and row.user_id == principal.user.id and row.revoked_at is None:
            RefreshTokenRepository.revoke(row, datetime.now(UTC))
            db.commit()

        ttl = int((principal.expires_at - datetime.now(UTC)).total_seconds())
        if ttl > 0:
            cache_set(jti_blacklist_key(principal.jti), "1", ttl)
