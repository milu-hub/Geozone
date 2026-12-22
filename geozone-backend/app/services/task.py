"""异步任务状态：Redis key `gz:{env}:task:pub:{task_id}`，TTL 24h（详细设计 4.6 / 6.2）。

状态结构（统一供 9.5 锚定重算、15.x 导入导出任务共用）：
{
  "task_id", "kind": "export"|"import"|"floor_reanchor", "status": "pending"|"running"|"done"|"failed",
  "progress": 0..100, "user_id", "project_id", "result": dict|null, "error": str|null, "created_at": iso
}
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal, cast

from app.core.exceptions import ResourceUnavailable, TaskNotFound
from app.core.redis import cache_get, cache_set, task_key
from app.core.storage import presigned_get_url
from app.models.user import User
from app.schemas.task import TaskStatusOut

TASK_TTL_SECONDS = 86400
TASK_STATUS_VALUES = ("pending", "running", "done", "failed")
TASK_DOWNLOAD_URL_TTL_SECONDS = 600


def build_task_state(
    task_id: str,
    *,
    kind: str,
    user_id: object,
    project_id: object | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "task_id": task_id,
        "kind": kind,
        "status": "pending",
        "progress": 0,
        "user_id": str(user_id),
        "project_id": str(project_id) if project_id is not None else None,
        "result": None,
        "error": None,
        "created_at": datetime.now(UTC).isoformat(),
    }
    if extra:
        state.update(extra)
    return state


def write_task_state(task_id: str, state: dict[str, Any]) -> bool:
    """写入任务状态；Redis 不可用返回 False（调用方可决定是否 503）。"""
    return cache_set(task_key(task_id), json.dumps(state, ensure_ascii=False), TASK_TTL_SECONDS)


def read_task_state(task_id: str) -> dict[str, Any] | None:
    raw = cache_get(task_key(task_id))
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def update_task_state(task_id: str, **changes: Any) -> bool:
    state = read_task_state(task_id)
    if state is None:
        return False
    state.update(changes)
    return write_task_state(task_id, state)


class TaskService:
    @staticmethod
    def get_task(user: User, task_id: str) -> TaskStatusOut:
        """仅任务发起者可查询（他人/不存在统一 404 TASK_NOT_FOUND）。"""
        state = read_task_state(task_id)
        if state is None or str(state.get("user_id") or "") != str(user.id):
            raise TaskNotFound()
        status = str(state.get("status") or "pending")
        if status == "queued":
            status = "pending"
        if status not in TASK_STATUS_VALUES:
            status = "pending"
        result = state.get("result")
        response_result: dict[str, Any] | None = (
            dict(result) if isinstance(result, dict) else None
        )
        if status == "done" and response_result is not None and response_result.get("object_key"):
            # 导出产物：任务状态只存对象键，查询时现场签发短时效下载 URL
            object_key = str(response_result.pop("object_key"))
            try:
                download_url = presigned_get_url(object_key, TASK_DOWNLOAD_URL_TTL_SECONDS)
            except Exception as exc:  # noqa: BLE001 - 对象存储不可用统一 503
                raise ResourceUnavailable("对象存储暂不可用") from exc
            response_result["download_url"] = download_url
            response_result["expires_in"] = TASK_DOWNLOAD_URL_TTL_SECONDS
        error = state.get("error")
        progress = state.get("progress")
        return TaskStatusOut(
            task_id=str(state.get("task_id") or state.get("id") or task_id),
            kind=str(state.get("kind") or state.get("type") or "unknown"),
            status=cast(Literal["pending", "running", "done", "failed"], status),
            progress=int(progress) if isinstance(progress, (int, float)) else 0,
            result=response_result,
            error=str(error) if error else None,
        )
