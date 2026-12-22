from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.security import HTTPAuthorizationCredentials
from redis.exceptions import RedisError
from starlette.requests import Request

from app.core import deps
from app.core.config import get_settings
from app.core.exceptions import RateLimited, ResourceUnavailable, Unauthorized
from app.core.redis import jti_blacklist_key, login_rate_key, user_rate_key
from app.core.security import create_access_token
from app.models.enums import UserStatus
from app.models.user import User


def _make_request(headers: dict[str, str] | None = None, host: str = "9.9.9.9") -> Request:
    raw_headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": raw_headers,
            "client": (host, 1234),
        }
    )


def _active_user() -> User:
    return User(id=uuid.uuid4(), status=UserStatus.ACTIVE.value)


class _FakeRedis:
    def __init__(self, result: list[int] | None = None, exc: Exception | None = None) -> None:
        self._result = result
        self._exc = exc
        self.calls: list[tuple[object, ...]] = []

    def eval(self, script: str, numkeys: int, *args: object) -> list[int]:
        self.calls.append(args)
        if self._exc is not None:
            raise self._exc
        assert self._result is not None
        return self._result


# ---- Bearer 提取 ----


def test_bearer_token_missing_or_wrong_scheme_rejected():
    with pytest.raises(Unauthorized):
        deps.get_bearer_token(None)
    with pytest.raises(Unauthorized):
        deps.get_bearer_token(HTTPAuthorizationCredentials(scheme="Basic", credentials="abc"))


def test_bearer_token_extracted():
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="jwt-token")
    assert deps.get_bearer_token(creds) == "jwt-token"


# ---- get_current_principal ----


def test_principal_valid_token(monkeypatch):
    user = _active_user()
    monkeypatch.setattr(deps, "cache_get", lambda key: None)
    monkeypatch.setattr(deps.UserRepository, "get", staticmethod(lambda db, uid: user))

    token = create_access_token(str(user.id))
    principal = deps.get_current_principal(token=token, db=None)  # type: ignore[arg-type]

    assert principal.user is user
    assert principal.jti
    assert principal.expires_at > datetime.now(UTC)


def test_principal_revoked_jti_rejected(monkeypatch):
    monkeypatch.setattr(deps, "cache_get", lambda key: "1")
    token = create_access_token(str(uuid.uuid4()))
    with pytest.raises(Unauthorized) as exc_info:
        deps.get_current_principal(token=token, db=None)  # type: ignore[arg-type]
    assert "已失效" in exc_info.value.message


def test_principal_checks_jti_blacklist_key(monkeypatch):
    seen: list[str] = []

    def fake_get(key: str) -> str | None:
        seen.append(key)
        return None

    user = _active_user()
    monkeypatch.setattr(deps, "cache_get", fake_get)
    monkeypatch.setattr(deps.UserRepository, "get", staticmethod(lambda db, uid: user))

    token = create_access_token(str(user.id))
    principal = deps.get_current_principal(token=token, db=None)  # type: ignore[arg-type]
    assert seen == [jti_blacklist_key(principal.jti)]


def test_principal_degrades_to_jwt_when_redis_down(monkeypatch):
    """Redis 不可用时 cache_get 返回 None → 退化为纯 JWT 校验（详细设计 5.1）。"""

    def boom() -> None:
        raise RedisError("redis down")

    user = _active_user()
    monkeypatch.setattr("app.core.redis.get_redis_client", boom)
    monkeypatch.setattr(deps.UserRepository, "get", staticmethod(lambda db, uid: user))

    token = create_access_token(str(user.id))
    principal = deps.get_current_principal(token=token, db=None)  # type: ignore[arg-type]
    assert principal.user is user


def test_principal_unknown_or_banned_user_rejected(monkeypatch):
    monkeypatch.setattr(deps, "cache_get", lambda key: None)
    token = create_access_token(str(uuid.uuid4()))

    monkeypatch.setattr(deps.UserRepository, "get", staticmethod(lambda db, uid: None))
    with pytest.raises(Unauthorized):
        deps.get_current_principal(token=token, db=None)  # type: ignore[arg-type]

    banned = User(id=uuid.uuid4(), status=UserStatus.BANNED.value)
    monkeypatch.setattr(deps.UserRepository, "get", staticmethod(lambda db, uid: banned))
    token2 = create_access_token(str(banned.id))
    with pytest.raises(Unauthorized):
        deps.get_current_principal(token=token2, db=None)  # type: ignore[arg-type]


def test_principal_invalid_sub_rejected(monkeypatch):
    monkeypatch.setattr(deps, "cache_get", lambda key: None)
    token = create_access_token("not-a-uuid")
    with pytest.raises(Unauthorized):
        deps.get_current_principal(token=token, db=None)  # type: ignore[arg-type]


def test_get_current_user_returns_principal_user():
    user = _active_user()
    principal = deps.Principal(user=user, jti="j1", expires_at=datetime.now(UTC) + timedelta(minutes=5))
    assert deps.get_current_user(principal) is user


# ---- 滑动窗口限流 ----


def test_rate_limit_allows_under_limit(monkeypatch):
    fake = _FakeRedis(result=[1, 1, 0])
    monkeypatch.setattr(deps, "get_redis_client", lambda: fake)
    deps._enforce_rate_limit("gz:dev:rate:u:t:global", 120, 60)
    assert len(fake.calls) == 1
    args = fake.calls[0]
    # args = (key, now_ms, window_ms, limit, member)
    assert args[0] == "gz:dev:rate:u:t:global"
    assert args[2] == 60_000
    assert args[3] == 120


def test_rate_limit_rejects_over_limit_with_retry_after(monkeypatch):
    fake = _FakeRedis(result=[0, 5, 12_345])
    monkeypatch.setattr(deps, "get_redis_client", lambda: fake)
    with pytest.raises(RateLimited) as exc_info:
        deps._enforce_rate_limit("gz:dev:rate:login:ip:1.2.3.4", 5, 60)
    assert exc_info.value.headers["Retry-After"] == "13"


def test_rate_limit_redis_down_returns_503(monkeypatch):
    fake = _FakeRedis(exc=RedisError("connection refused"))
    monkeypatch.setattr(deps, "get_redis_client", lambda: fake)
    with pytest.raises(ResourceUnavailable) as exc_info:
        deps._enforce_rate_limit("k", 5, 60)
    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "RESOURCE_UNAVAILABLE"


def test_client_ip_prefers_forwarded_header():
    req = _make_request(headers={"X-Forwarded-For": "1.2.3.4, 10.0.0.1"})
    assert deps.client_ip(req) == "1.2.3.4"
    assert deps.client_ip(_make_request()) == "9.9.9.9"


def test_login_rate_limit_uses_ip_key_and_setting(monkeypatch):
    captured: dict[str, object] = {}

    def fake_limit(key: str, limit: int, window_seconds: int) -> None:
        captured.update(key=key, limit=limit, window=window_seconds)

    monkeypatch.setattr(deps, "_enforce_rate_limit", fake_limit)
    req = _make_request(headers={"X-Forwarded-For": "1.2.3.4"})
    deps.rate_limit_login(req)

    settings = get_settings()
    assert captured == {
        "key": login_rate_key("1.2.3.4"),
        "limit": settings.rate_limit_login_per_minute,
        "window": 60,
    }


def test_global_and_write_rate_limits_use_user_keys(monkeypatch):
    captured: list[tuple[str, int, int]] = []

    def fake_limit(key: str, limit: int, window_seconds: int) -> None:
        captured.append((key, limit, window_seconds))

    monkeypatch.setattr(deps, "_enforce_rate_limit", fake_limit)
    user = _active_user()
    principal = deps.Principal(user=user, jti="j", expires_at=datetime.now(UTC) + timedelta(minutes=5))

    deps.rate_limit_global(principal)
    deps.rate_limit_write(principal)

    settings = get_settings()
    assert captured == [
        (user_rate_key(str(user.id), "global"), settings.rate_limit_global_per_minute, 60),
        (user_rate_key(str(user.id), "write"), settings.rate_limit_write_per_minute, 60),
    ]
