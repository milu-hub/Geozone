"""异步任务出参（接口文档 15.3，BackgroundTasks + Redis 任务状态）。"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class TaskAcceptedOut(BaseModel):
    task_id: str


TaskStatusLiteral = Literal["pending", "running", "done", "failed"]


class TaskStatusOut(BaseModel):
    task_id: str
    kind: str
    status: TaskStatusLiteral
    progress: int
    result: dict[str, Any] | None = None
    error: str | None = None
