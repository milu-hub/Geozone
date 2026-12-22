"""数据导入导出与异步任务路由（接口文档 15.1~15.3）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.importexport import ExportCreateRequest, ImportCreateRequest
from app.schemas.task import TaskAcceptedOut, TaskStatusOut
from app.services.importexport import ExportService, ImportService
from app.services.task import TaskService

router = APIRouter(tags=["importexport"], dependencies=[Depends(rate_limit_global)])


@router.post(
    "/api/v1/projects/{project_id}/exports",
    response_model=TaskAcceptedOut,
    status_code=202,
    dependencies=[Depends(rate_limit_write)],
)
def create_export(
    project_id: uuid.UUID,
    payload: ExportCreateRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskAcceptedOut:
    return ExportService.start_export(db, user, project_id, payload, background_tasks)


@router.post(
    "/api/v1/projects/{project_id}/imports",
    response_model=TaskAcceptedOut,
    status_code=202,
    dependencies=[Depends(rate_limit_write)],
)
def create_import(
    project_id: uuid.UUID,
    payload: ImportCreateRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskAcceptedOut:
    return ImportService.start_import(db, user, project_id, payload, background_tasks)


@router.get("/api/v1/tasks/{task_id}", response_model=TaskStatusOut)
def get_task(
    task_id: str,
    user: User = Depends(get_current_user),
) -> TaskStatusOut:
    return TaskService.get_task(user, task_id)
