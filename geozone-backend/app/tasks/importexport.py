"""导入导出后台任务（接口 15.1/15.2）：执行导出生成/导入落库并更新 Redis 任务状态。"""

from __future__ import annotations

import logging
import traceback
import uuid
from typing import Any

from app.core.database import SessionLocal
from app.core.exceptions import AppError, ValidationFailed
from app.core.storage import put_bytes
from app.repositories.attachment import AttachmentRepository
from app.repositories.project import ProjectRepository
from app.repositories.user import UserRepository
from app.services.importexport import (
    apply_import,
    load_attachment_bytes,
    produce_export,
)
from app.services.task import build_task_state, read_task_state, write_task_state

logger = logging.getLogger("geozone.tasks.importexport")


def _error_text(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.message
    return "任务执行失败"


def _write(task_id: str, state: dict[str, Any], **changes: Any) -> None:
    state.update(changes)
    write_task_state(task_id, state)


def run_export_task(
    task_id: str,
    user_id: str,
    project_id: str,
    fmt: str,
    include: list[str],
    region_id: str | None,
) -> None:
    """15.1 导出任务：生成产物写入 RustFS，任务状态保存对象键（查询时签发下载 URL）。"""
    db = SessionLocal()
    state = read_task_state(task_id) or build_task_state(
        task_id, kind="export", user_id=user_id, project_id=project_id
    )
    _write(task_id, state, status="running", progress=10, error=None)
    try:
        project = ProjectRepository.get(db, uuid.UUID(project_id))
        if project is None:
            raise ValidationFailed("项目不存在")
        region_uuid = uuid.UUID(region_id) if region_id else None
        data, ext, content_type, summary = produce_export(
            db, project, fmt, include, region_uuid
        )
        _write(task_id, state, progress=70)
        object_key = f"exports/{project_id}/{task_id}/export.{ext}"
        put_bytes(object_key, data, content_type)
        _write(
            task_id,
            state,
            status="done",
            progress=100,
            error=None,
            result={
                "object_key": object_key,
                "format": fmt,
                "bytes": len(data),
                **summary,
            },
        )
    except Exception as exc:  # noqa: BLE001 - 后台任务不向调用方抛错，状态反映失败
        db.rollback()
        logger.warning(
            "导出任务失败 task=%s: %s\n%s", task_id, exc, traceback.format_exc()
        )
        _write(task_id, state, status="failed", progress=100, result=None, error=_error_text(exc))
    finally:
        db.close()


def run_import_task(
    task_id: str,
    user_id: str,
    project_id: str,
    attachment_id: str,
) -> None:
    """15.2 导入任务：读取附件 → 解析 → 逐项落库，结果/错误列表写任务状态。"""
    db = SessionLocal()
    state = read_task_state(task_id) or build_task_state(
        task_id, kind="import", user_id=user_id, project_id=project_id
    )
    _write(task_id, state, status="running", progress=10, error=None)
    try:
        user = UserRepository.get(db, uuid.UUID(user_id))
        project = ProjectRepository.get(db, uuid.UUID(project_id))
        attachment = AttachmentRepository.get(db, uuid.UUID(attachment_id))
        if user is None or project is None or attachment is None:
            raise ValidationFailed("导入任务上下文已失效")
        raw = load_attachment_bytes(attachment)
        _write(task_id, state, progress=30)
        summary = apply_import(db, user, project, raw)
        _write(task_id, state, status="done", progress=100, result=summary, error=None)
    except Exception as exc:  # noqa: BLE001 - 后台任务不向调用方抛错，状态反映失败
        db.rollback()
        logger.warning(
            "导入任务失败 task=%s: %s\n%s", task_id, exc, traceback.format_exc()
        )
        _write(task_id, state, status="failed", progress=100, result=None, error=_error_text(exc))
    finally:
        db.close()
