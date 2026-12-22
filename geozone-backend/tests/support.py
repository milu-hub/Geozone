"""集成测试支撑：账号工厂 + 数据/缓存清理（需要运行中的 PostgreSQL 与 Redis）。"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.database import engine
from app.core.redis import get_redis_client

TEST_PASSWORD = "Passw0rd123"


def infra_ready() -> bool:
    """PostgreSQL 与 Redis 均可达时返回 True；否则集成测试跳过。"""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        get_redis_client().ping()
        return True
    except Exception:  # noqa: BLE001 - 探测失败即视为基础设施未就绪
        return False


class AccountFactory:
    """为每个测试创建唯一账号，结束后清理 DB 行与测试产生的 Redis key。"""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.usernames: list[str] = []
        self.user_ids: list[str] = []

    def register(
        self,
        prefix: str = "t",
        *,
        password: str = TEST_PASSWORD,
        nickname: str = "测试用户",
    ) -> dict[str, Any]:
        suffix = uuid.uuid4().hex[:10]
        username = f"{prefix}_{suffix}"[:32]
        email = f"{username}@example.com"
        resp = self.client.post(
            "/api/v1/auth/register",
            json={
                "username": username,
                "email": email,
                "password": password,
                "nickname": nickname,
            },
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        self.usernames.append(username)
        self.user_ids.append(body["user"]["id"])
        return {
            "username": username,
            "email": email,
            "password": password,
            "tokens": body,
            "id": body["user"]["id"],
        }

    def login(self, account: dict[str, Any]) -> dict[str, Any]:
        resp = self.client.post(
            "/api/v1/auth/login",
            json={
                "username_or_email": account["username"],
                "password": account["password"],
            },
        )
        assert resp.status_code == 200, resp.text
        return resp.json()

    def auth_headers(self, account: dict[str, Any]) -> dict[str, str]:
        return {"Authorization": f"Bearer {account['tokens']['access_token']}"}

    def cleanup(self) -> None:
        with engine.begin() as conn:
            for username in self.usernames:
                uid = conn.execute(
                    text("SELECT id FROM users WHERE username = :u"), {"u": username}
                ).scalar()
                if uid is None:
                    continue
                self._delete_projects(conn, uid)
                conn.execute(
                    text("DELETE FROM permissions WHERE created_by = :uid"), {"uid": uid}
                )
                conn.execute(text("DELETE FROM refresh_tokens WHERE user_id = :uid"), {"uid": uid})
                conn.execute(text("DELETE FROM favorites WHERE user_id = :uid"), {"uid": uid})
                conn.execute(
                    text("DELETE FROM navigation_history WHERE user_id = :uid"), {"uid": uid}
                )
                conn.execute(
                    text(
                        "DELETE FROM workspace_members WHERE user_id = :uid OR workspace_id IN "
                        "(SELECT id FROM workspaces WHERE owner_id = :uid)"
                    ),
                    {"uid": uid},
                )
                conn.execute(text("DELETE FROM workspaces WHERE owner_id = :uid"), {"uid": uid})
                conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": uid})

            # 测试创建的平台预置对象类型（统一 tst_ 前缀，project_id IS NULL）
            conn.execute(
                text(
                    "DELETE FROM attribute_definitions WHERE object_type_id IN "
                    "(SELECT id FROM object_types WHERE project_id IS NULL AND code LIKE 'tst_%')"
                )
            )
            conn.execute(
                text(
                    "DELETE FROM object_types WHERE project_id IS NULL AND code LIKE 'tst_%'"
                )
            )

        try:
            redis = get_redis_client()
            for key in list(redis.scan_iter("gz:dev:rate:*")):
                if ":ip:testclient" in key or ":fail:" in key:
                    redis.delete(key)
                elif any(uid in key for uid in self.user_ids):
                    redis.delete(key)
            for key in list(redis.scan_iter("gz:dev:auth:pub:jti:*")):
                redis.delete(key)
        except Exception:  # noqa: BLE001 - 清理失败不影响测试结论
            pass

    @staticmethod
    def _delete_projects(conn: Any, uid: str) -> None:
        """删除用户名下/其空间内项目的全部关联数据（按外键依赖倒序）。"""
        pids = (
            "SELECT id FROM map_projects WHERE created_by = :uid OR workspace_id IN "
            "(SELECT id FROM workspaces WHERE owner_id = :uid)"
        )
        object_ids = f"SELECT id FROM map_objects WHERE project_id IN ({pids})"
        floor_ids = (
            "SELECT id FROM floors WHERE building_id IN "
            f"(SELECT object_id FROM buildings WHERE object_id IN ({object_ids}))"
        )
        params = {"uid": uid}
        statements = [
            f"DELETE FROM connections WHERE floor_id IN ({floor_ids})",
            f"DELETE FROM doors WHERE object_id IN ({object_ids}) OR floor_id IN ({floor_ids})",
            f"DELETE FROM spaces WHERE object_id IN ({object_ids})",
            f"DELETE FROM connectors WHERE object_id IN ({object_ids})",
            f"DELETE FROM floors WHERE id IN ({floor_ids})",
            f"DELETE FROM buildings WHERE object_id IN ({object_ids})",
            f"DELETE FROM roads WHERE object_id IN ({object_ids})",
            f"DELETE FROM edit_logs WHERE object_id IN ({object_ids}) OR user_id = :uid",
            f"DELETE FROM object_versions WHERE object_id IN ({object_ids})",
            f"UPDATE map_objects SET parent_id = NULL WHERE project_id IN ({pids})",
            f"DELETE FROM map_objects WHERE project_id IN ({pids})",
            "DELETE FROM attribute_definitions WHERE object_type_id IN "
            f"(SELECT id FROM object_types WHERE project_id IN ({pids}))",
            f"DELETE FROM object_types WHERE project_id IN ({pids})",
            f"DELETE FROM map_layers WHERE project_id IN ({pids})",
            f"UPDATE regions SET parent_id = NULL WHERE project_id IN ({pids})",
            f"DELETE FROM regions WHERE project_id IN ({pids})",
            f"DELETE FROM map_versions WHERE project_id IN ({pids})",
            f"DELETE FROM map_templates WHERE source_project_id IN ({pids}) OR created_by = :uid",
            f"DELETE FROM map_projects WHERE id IN ({pids})",
        ]
        for sql in statements:
            conn.execute(text(sql), params)
