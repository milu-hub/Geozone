"""对象编辑锁（接口 8.8，详细设计 5.3）。

- Redis key: lock:pub:obj:{object_id}；value JSON = {user_id, nickname, token}；TTL 300s。
- 心跳/释放使用 Lua 对比原始 value 后 PEXPIRE/DEL，防误续/误删他人锁。
- Redis 不可用明确 503 RESOURCE_UNAVAILABLE（详细设计 6.3），不静默放行。
- 离线同步不持锁，回线走版本冲突检测（详细设计 5.4）。
"""

from __future__ import annotations

import json
import secrets
import uuid

from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    LockHeldByOther,
    NotFound,
    ResourceUnavailable,
)
from app.core.redis import get_redis_client, object_lock_key
from app.models.enums import PermissionLevel
from app.models.map import MapObject
from app.models.user import User
from app.repositories.object import ObjectRepository
from app.services.permission import PermissionService

LOCK_TTL_SECONDS = 300

_REFRESH_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('PEXPIRE', KEYS[1], ARGV[2])
end
return 0
"""

_RELEASE_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
"""


def _key(object_id: uuid.UUID) -> str:
    return object_lock_key(str(object_id))


def _lock_json(user: User, token: str) -> str:
    return json.dumps(
        {"user_id": str(user.id), "nickname": user.nickname, "token": token},
        ensure_ascii=False,
    )


def _parse(raw: str | bytes) -> dict:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ResourceUnavailable("对象锁状态异常，请稍后重试") from exc
    return data if isinstance(data, dict) else {}


def _load_object_for_lock(db: Session, user: User, object_id: uuid.UUID) -> MapObject:
    obj = ObjectRepository.get(db, object_id)
    if obj is None:
        raise NotFound("对象不存在")
    PermissionService.require_object(db, obj, user, PermissionLevel.EDIT.value)
    return obj


class ObjectLockService:
    @staticmethod
    def acquire(db: Session, user: User, object_id: uuid.UUID) -> tuple[str, int]:
        _load_object_for_lock(db, user, object_id)
        key = _key(object_id)
        token = "lk_" + secrets.token_urlsafe(16)
        try:
            client = get_redis_client()
            if client.set(key, _lock_json(user, token), nx=True, ex=LOCK_TTL_SECONDS):
                return token, LOCK_TTL_SECONDS
            existing = client.get(key)
            if existing:
                info = _parse(existing)
                if info.get("user_id") == str(user.id):
                    # 自己已持锁：刷新租约并返回原 token（幂等重入）
                    client.expire(key, LOCK_TTL_SECONDS)
                    return str(info.get("token", token)), LOCK_TTL_SECONDS
                ttl = int(client.ttl(key))
                raise LockHeldByOther(
                    details={
                        "holder": info.get("nickname"),
                        "remaining_seconds": max(ttl, 0),
                    }
                )
            # 竞争瞬间锁过期：重试一次
            if client.set(key, _lock_json(user, token), nx=True, ex=LOCK_TTL_SECONDS):
                return token, LOCK_TTL_SECONDS
            raise LockHeldByOther("对象正被他人编辑", details={"reason": "lock_contended"})
        except RedisError as exc:
            raise ResourceUnavailable("编辑锁服务暂不可用") from exc

    @staticmethod
    def refresh(db: Session, user: User, object_id: uuid.UUID, lock_token: str) -> int:
        _load_object_for_lock(db, user, object_id)
        key = _key(object_id)
        try:
            client = get_redis_client()
            raw = client.get(key)
            if raw is None:
                raise LockHeldByOther(
                    "锁不存在或已过期", details={"reason": "lock_not_found"}
                )
            info = _parse(raw)
            if info.get("user_id") != str(user.id) or info.get("token") != lock_token:
                raise LockHeldByOther(
                    "lock_token 无效或锁不属于当前用户",
                    details={"reason": "lock_mismatch"},
                )
            refreshed = client.eval(_REFRESH_LUA, 1, key, raw, LOCK_TTL_SECONDS * 1000)
            if not int(refreshed):
                raise LockHeldByOther(
                    "锁已失效，请重新获取", details={"reason": "lock_not_found"}
                )
            return LOCK_TTL_SECONDS
        except RedisError as exc:
            raise ResourceUnavailable("编辑锁服务暂不可用") from exc

    @staticmethod
    def release(db: Session, user: User, object_id: uuid.UUID, lock_token: str) -> None:
        _load_object_for_lock(db, user, object_id)
        key = _key(object_id)
        try:
            client = get_redis_client()
            raw = client.get(key)
            if raw is None:
                return  # 幂等：锁已过期视为已释放
            info = _parse(raw)
            if info.get("user_id") != str(user.id) or info.get("token") != lock_token:
                raise LockHeldByOther(
                    "lock_token 无效或锁不属于当前用户",
                    details={"reason": "lock_mismatch"},
                )
            client.eval(_RELEASE_LUA, 1, key, raw)
        except RedisError as exc:
            raise ResourceUnavailable("编辑锁服务暂不可用") from exc

    @staticmethod
    def ensure_write_allowed(
        object_id: uuid.UUID, user_id: uuid.UUID, lock_token: str | None
    ) -> None:
        """在线写接口校验：他人持锁 409；自己持锁必须携带匹配的 lock_token。"""
        key = _key(object_id)
        try:
            client = get_redis_client()
            raw = client.get(key)
            if raw is None:
                return
            info = _parse(raw)
            if info.get("user_id") != str(user_id):
                ttl = int(client.ttl(key))
                raise LockHeldByOther(
                    details={
                        "holder": info.get("nickname"),
                        "remaining_seconds": max(ttl, 0),
                    }
                )
            if not lock_token or info.get("token") != lock_token:
                raise LockHeldByOther(
                    "对象已被你锁定，请携带有效的 X-Lock-Token",
                    details={"reason": "lock_token_required"},
                )
        except RedisError as exc:
            raise ResourceUnavailable("编辑锁服务暂不可用") from exc
