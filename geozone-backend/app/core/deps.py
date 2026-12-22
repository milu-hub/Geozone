"""FastAPI 公共依赖：数据库会话、Bearer 鉴权与限流（详细设计 5.1 / 6.3 / 7.3）。

鉴权约定：
- Access JWT 校验签名/类型/exp，并查 jti 黑名单；黑名单**仅查 Redis**。
- Redis 不可用时退化为纯 JWT 校验（撤销/登出最长延迟 = access 剩余 TTL ≤ 15 分钟）。
- 每次认证从 DB 加载用户，软删除/停用账号立即失效。

限流约定（接口文档 1.7 / 详细设计 7.3）：
- 登录 5 次/分钟/IP；全局 120 次/分钟/用户；写接口 30 次/分钟/用户。
- Redis 滑动窗口（ZSET 记录窗口内请求时间戳，Lua 原子执行）。
- Redis 不可用时明确抛 503 RESOURCE_UNAVAILABLE，不静默放行（详细设计 6.3）。
"""

from __future__ import annotations

import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.exceptions import RateLimited, ResourceUnavailable, Unauthorized
from app.core.redis import (
    cache_get,
    get_redis_client,
    jti_blacklist_key,
    login_rate_key,
    user_rate_key,
)
from app.core.security import decode_access_token
from app.models.enums import UserStatus
from app.models.user import User
from app.repositories.user import UserRepository

__all__ = [
    "Principal",
    "client_ip",
    "get_bearer_token",
    "get_current_principal",
    "get_current_user",
    "get_db",
    "rate_limit_global",
    "rate_limit_login",
    "rate_limit_write",
]

_bearer = HTTPBearer(auto_error=False, description="Bearer Access JWT")

# 滑动窗口限流：KEYS[1]=计数 key；ARGV[1]=当前毫秒；ARGV[2]=窗口毫秒；ARGV[3]=上限；ARGV[4]=本次请求成员
# 返回 {是否放行(1/0), 当前窗口计数, 建议重试毫秒数}
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local current = redis.call('ZCARD', key)
if current >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry_ms = window
  if oldest[2] then
    retry_ms = tonumber(oldest[2]) + window - now
  end
  return {0, current, math.ceil(retry_ms)}
end
redis.call('ZADD', key, now, ARGV[4])
redis.call('PEXPIRE', key, window)
return {1, current + 1, 0}
"""


@dataclass(frozen=True, slots=True)
class Principal:
    """已认证请求主体：用户 + 当前 Access Token 的 jti/exp（登出时按 exp 拉黑至过期）。"""

    user: User
    jti: str
    expires_at: datetime


# ---- Bearer 鉴权 ----


def get_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """提取 `Authorization: Bearer <jwt>`；缺失或格式错误统一 401。"""
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials
    ):
        raise Unauthorized()
    return credentials.credentials


def _is_jti_revoked(jti: str) -> bool:
    """jti 黑名单仅查 Redis；cache_get 内部吞掉 RedisError，等价于降级为纯 JWT 校验。"""
    return cache_get(jti_blacklist_key(jti)) is not None


def get_current_principal(
    token: str = Depends(get_bearer_token),
    db: Session = Depends(get_db),
) -> Principal:
    """解析并校验 Access JWT，返回当前用户与令牌元信息。"""
    payload = decode_access_token(token)
    jti = str(payload["jti"])
    if _is_jti_revoked(jti):
        raise Unauthorized("凭证已失效，请重新登录")

    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise Unauthorized("无效的凭证") from exc

    user = UserRepository.get(db, user_id)
    if user is None or user.status != UserStatus.ACTIVE.value:
        raise Unauthorized("账号不存在或不可用")

    expires_at = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
    return Principal(user=user, jti=jti, expires_at=expires_at)


def get_current_user(principal: Principal = Depends(get_current_principal)) -> User:
    """仅需当前用户的接口使用；需要 jti/exp（如登出）时直接依赖 Principal。"""
    return principal.user


# ---- 限流（Redis 滑动窗口）----


def client_ip(request: Request) -> str:
    """客户端 IP：优先取反向代理（Caddy）写入的 X-Forwarded-For 首段。"""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def _enforce_rate_limit(key: str, limit: int, window_seconds: int) -> None:
    now_ms = int(time.time() * 1000)
    window_ms = window_seconds * 1000
    member = f"{now_ms}-{secrets.token_hex(6)}"
    try:
        allowed, _count, retry_ms = get_redis_client().eval(
            _SLIDING_WINDOW_LUA, 1, key, now_ms, window_ms, limit, member
        )
    except RedisError as exc:
        # 详细设计 6.3：限流在 Redis 不可用时明确报错，不静默放行
        raise ResourceUnavailable("限流服务暂不可用") from exc
    if not int(allowed):
        retry_after = max(1, (int(retry_ms) + 999) // 1000)
        raise RateLimited(retry_after=retry_after)


def rate_limit_login(request: Request) -> None:
    """登录限流：5 次/分钟/IP（公开接口，按 IP 计数）。"""
    settings = get_settings()
    _enforce_rate_limit(
        login_rate_key(client_ip(request)),
        settings.rate_limit_login_per_minute,
        60,
    )


def rate_limit_global(principal: Principal = Depends(get_current_principal)) -> None:
    """全局限流：120 次/分钟/用户。"""
    settings = get_settings()
    _enforce_rate_limit(
        user_rate_key(str(principal.user.id), "global"),
        settings.rate_limit_global_per_minute,
        60,
    )


def rate_limit_write(principal: Principal = Depends(get_current_principal)) -> None:
    """写接口限流：30 次/分钟/用户。"""
    settings = get_settings()
    _enforce_rate_limit(
        user_rate_key(str(principal.user.id), "write"),
        settings.rate_limit_write_per_minute,
        60,
    )
