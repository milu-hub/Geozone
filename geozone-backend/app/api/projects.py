"""地图项目路由（接口文档 4.1~4.8）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.common import Page
from app.schemas.project import (
    ProjectCreateRequest,
    ProjectDetailOut,
    ProjectOut,
    ProjectUpdateRequest,
    ProjectVersionCreateRequest,
    ProjectVersionOut,
    RestoreResult,
)
from app.services.project import ProjectService

router = APIRouter(
    prefix="/api/v1/projects",
    tags=["projects"],
    dependencies=[Depends(rate_limit_global)],
)


@router.get("", response_model=Page[ProjectOut])
def list_projects(
    workspace_id: uuid.UUID | None = Query(None),
    q: str | None = Query(None, max_length=64),
    mine: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[ProjectOut]:
    return ProjectService.list_projects(
        db,
        user,
        workspace_id=workspace_id,
        q=q,
        mine=mine,
        page=page,
        page_size=page_size,
    )


@router.post(
    "",
    response_model=ProjectOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_project(
    payload: ProjectCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    return ProjectService.create_project(db, user, payload)


@router.get("/{project_id}", response_model=ProjectDetailOut)
def get_project(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectDetailOut:
    return ProjectService.get_project(db, user, project_id)


@router.patch(
    "/{project_id}",
    response_model=ProjectOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectOut:
    return ProjectService.update_project(db, user, project_id, payload)


@router.delete(
    "/{project_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_project(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    ProjectService.delete_project(db, user, project_id)
    return Response(status_code=204)


@router.post(
    "/{project_id}/versions",
    response_model=ProjectVersionOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_version(
    project_id: uuid.UUID,
    payload: ProjectVersionCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProjectVersionOut:
    return ProjectService.create_version(db, user, project_id, payload)


@router.get("/{project_id}/versions", response_model=Page[ProjectVersionOut])
def list_versions(
    project_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[ProjectVersionOut]:
    return ProjectService.list_versions(db, user, project_id, page, page_size)


@router.post(
    "/{project_id}/versions/{version_no}/restore",
    response_model=RestoreResult,
    dependencies=[Depends(rate_limit_write)],
)
def restore_version(
    project_id: uuid.UUID,
    version_no: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RestoreResult:
    return ProjectService.restore_version(db, user, project_id, version_no)
