from __future__ import annotations

from app.core import redis as r


def test_object_cache_key_user_scoped():
    assert r.object_cache_key("u-1", "obj-9") == "gz:dev:obj:u:u-1:obj-9"


def test_group_shared_cache_not_user_scoped():
    key = r.group_object_cache_key("ws-7", "obj-9")
    assert key == "gz:dev:obj:g:ws-7:obj-9"
    assert ":u:" not in key


def test_lock_and_rate_keys():
    assert r.object_lock_key("obj-9") == "gz:dev:lock:pub:obj:obj-9"
    assert r.login_rate_key("1.2.3.4") == "gz:dev:rate:login:ip:1.2.3.4"
    assert r.user_rate_key("u-1", "write") == "gz:dev:rate:u:u-1:write"


def test_auth_and_task_keys():
    assert r.jti_blacklist_key("jti-1") == "gz:dev:auth:pub:jti:jti-1"
    assert r.idempotency_key("c-001") == "gz:dev:opid:pub:c-001"
    assert r.task_key("t-1") == "gz:dev:task:pub:t-1"
    assert r.nav_graph_key("b-1") == "gz:dev:nav:pub:building:b-1"
    assert r.permission_cache_key("ws-7", "res-h") == "gz:dev:auth:g:ws-7:perm:res-h"
