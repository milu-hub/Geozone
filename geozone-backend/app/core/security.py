from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.core.config import get_settings
from app.core.exceptions import PasswordTooWeak, Unauthorized

JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"

# Argon2id 参数（详细设计 7.1：m=64MB, t=3, p=4）
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)


# ---- 密码 ----


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def validate_password_strength(password: str) -> None:
    """密码策略：≥8 位且同时包含字母和数字（详细设计 7.1）；不满足抛 PASSWORD_TOO_WEAK。"""
    ok = (
        len(password) >= 8
        and any(c.isalpha() for c in password)
        and any(c.isdigit() for c in password)
    )
    if not ok:
        raise PasswordTooWeak()


# ---- Access Token (JWT) ----


def create_access_token(
    user_id: str,
    *,
    expires_delta: timedelta | None = None,
    jti: str | None = None,
    now: datetime | None = None,
) -> str:
    """签发无状态 Access Token：claims = sub/jti/type/iat/exp（HS256，默认 15 分钟）。"""
    settings = get_settings()
    issued_at = now or datetime.now(UTC)
    expire = issued_at + (expires_delta or timedelta(minutes=settings.access_token_ttl_minutes))
    payload = {
        "sub": str(user_id),
        "jti": jti or secrets.token_urlsafe(16),
        "type": ACCESS_TOKEN_TYPE,
        "iat": int(issued_at.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """校验 JWT 签名/类型/exp；任何问题统一抛 UNAUTHORIZED（401）。"""
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise Unauthorized("登录已过期") from exc
    except jwt.InvalidTokenError as exc:
        raise Unauthorized("无效的凭证") from exc
    if payload.get("type") != ACCESS_TOKEN_TYPE or not payload.get("sub") or not payload.get("jti"):
        raise Unauthorized("无效的凭证")
    return payload


# ---- Refresh Token ----


def generate_refresh_token() -> tuple[str, str]:
    """生成 Refresh Token：返回 (明文, SHA-256 哈希)；明文只下发客户端，DB 只存哈希。"""
    raw = "rt_" + secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _resolve_times(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)
