from __future__ import annotations

import hashlib
from functools import lru_cache

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

_PUBLIC_SCOPE = "pub"


@lru_cache
def get_redis_client() -> Redis:
    """进程级 Redis 客户端（同步连接池，decode_responses=True）。"""
    return Redis.from_url(
        get_settings().redis_url,
        decode_responses=True,
        socket_timeout=2,
        socket_connect_timeout=1,
    )


def reset_redis_client() -> None:
    get_redis_client.cache_clear()


# ---- Key 命名规范（详细设计 6.1）----
# gz:{env}:{slot}:{scope}:{key}
#   slot  = obj | proj | search | lock | opid | task | rate | auth | nav
#   scope = u:{user_id}（私有数据，按用户隔离）| g:{group_id}（公共/团队按权限组共享）| pub
# 禁止把公共或团队数据缓存为 u:{user_id}（避免同一份数据被缓存 N 份）。


def user_scope(user_id: str) -> str:
    return f"u:{user_id}"


def group_scope(group_id: str) -> str:
    return f"g:{group_id}"


def make_key(slot: str, scope: str, *parts: str) -> str:
    env = get_settings().app_env
    segments = ["gz", env, slot, scope, *[str(p) for p in parts]]
    return ":".join(segments)


def object_cache_key(user_id: str, object_id: str) -> str:
    """用户私有对象详情缓存（obj:u:{uid}:{object_id}）。"""
    return make_key("obj", user_scope(user_id), object_id)


def group_object_cache_key(group_id: str, object_id: str) -> str:
    """团队/公共对象详情缓存（obj:g:{gid}:{object_id}）。"""
    return make_key("obj", group_scope(group_id), object_id)


def project_bbox_cache_key(group_id: str, bbox_hash: str) -> str:
    """分块下发查询缓存（obj:g:{gid}:bbox:{hash}）。"""
    return make_key("obj", group_scope(group_id), "bbox", bbox_hash)


def bbox_hash(params: str) -> str:
    return hashlib.sha1(params.encode("utf-8")).hexdigest()[:16]


def permission_cache_key(group_id: str, resource_hash: str) -> str:
    """权限判断结果缓存（auth:g:{gid}:perm:{res}）。"""
    return make_key("auth", group_scope(group_id), "perm", resource_hash)


def jti_blacklist_key(jti: str) -> str:
    """Access Token jti 黑名单（auth:pub:jti:{jti}）。"""
    return make_key("auth", _PUBLIC_SCOPE, "jti", jti)


def login_rate_key(ip: str) -> str:
    """登录限流计数（rate:login:ip:{ip}）。"""
    return make_key("rate", "login", f"ip:{ip}")


def login_fail_key(login: str) -> str:
    """登录失败计数（rate:login:fail:{account}），连续 5 次锁定 10 分钟（详细设计 7.1）。"""
    return make_key("rate", "login", f"fail:{login}")


def user_rate_key(user_id: str, bucket: str = "global") -> str:
    """用户级限流（rate:u:{uid}:{bucket}）。"""
    return make_key("rate", user_scope(user_id), bucket)


def idempotency_key(client_op_id: str) -> str:
    """幂等键 / 离线同步 client_op_id 去重（opid:pub:{id}）。"""
    return make_key("opid", _PUBLIC_SCOPE, client_op_id)


def object_lock_key(object_id: str) -> str:
    """在线编辑锁（lock:pub:obj:{object_id}）。"""
    return make_key("lock", _PUBLIC_SCOPE, "obj", object_id)


def nav_graph_key(building_id: str) -> str:
    """楼宇导航图缓存（nav:pub:building:{building_id}）。"""
    return make_key("nav", _PUBLIC_SCOPE, "building", building_id)


def task_key(task_id: str) -> str:
    """异步任务状态（task:pub:{task_id}）。"""
    return make_key("task", _PUBLIC_SCOPE, task_id)


# ---- 缓存读写（读路径降级：Redis 异常吞掉并按 cache miss 处理，详细设计 6.3）----


def cache_get(key: str) -> str | None:
    try:
        value = get_redis_client().get(key)
    except RedisError:
        return None
    return value if isinstance(value, str) else None


def cache_set(key: str, value: str, ttl_seconds: int = 300) -> bool:
    try:
        return bool(get_redis_client().set(key, value, ex=ttl_seconds))
    except RedisError:
        return False


def cache_delete(*keys: str) -> int:
    if not keys:
        return 0
    try:
        return int(get_redis_client().delete(*keys))
    except RedisError:
        return 0


def cache_incr(key: str, ttl_seconds: int) -> int | None:
    """计数 +1，首次创建时设置 TTL；Redis 不可用返回 None（降级语义由调用方决定）。"""
    try:
        client = get_redis_client()
        value = int(client.incr(key))
        if value == 1:
            client.expire(key, ttl_seconds)
        return int(value)
    except RedisError:
        return None


# ---- 业务缓存 TTL（详细设计 6.2）----

OBJECT_CACHE_TTL = 600
PROJECT_CHUNK_CACHE_TTL = 300
PERMISSION_CACHE_TTL = 300
NAV_CACHE_TTL = 3600


# ---- 按模式清理（失效链路；Redis 不可用时吞掉异常，TTL 兜底）----


def cache_delete_pattern(pattern: str) -> int:
    """SCAN 匹配并批量删除（避免 KEYS 阻塞）；Redis 不可用返回 0。"""
    try:
        client = get_redis_client()
        deleted = 0
        batch: list[str] = []
        for key in client.scan_iter(match=pattern, count=500):
            batch.append(str(key))
            if len(batch) >= 200:
                deleted += int(client.delete(*batch))
                batch.clear()
        if batch:
            deleted += int(client.delete(*batch))
        return deleted
    except RedisError:
        return 0


def cache_delete_prefix(prefix: str) -> int:
    return cache_delete_pattern(f"{prefix}*")
