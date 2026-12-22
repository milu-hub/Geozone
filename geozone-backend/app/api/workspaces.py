"""工作空间与成员路由（接口文档 4.9~4.12）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.common import Page
from app.schemas.workspace import (
    MemberCreateRequest,
    MemberOut,
    MemberUpdateRequest,
    WorkspaceCreateRequest,
    WorkspaceOut,
)
from app.services.workspace import WorkspaceService

router = APIRouter(
    prefix="/api/v1/workspaces",
    tags=["workspaces"],
    dependencies=[Depends(rate_limit_global)],
)


@router.get("", response_model=Page[WorkspaceOut])
def list_workspaces(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[WorkspaceOut]:
    return WorkspaceService.list_workspaces(db, user, page, page_size)


@router.post(
    "",
    response_model=WorkspaceOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_team_workspace(
    payload: WorkspaceCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkspaceOut:
    return WorkspaceService.create_team(db, user, payload)


@router.get("/{workspace_id}/members", response_model=Page[MemberOut])
def list_members(
    workspace_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[MemberOut]:
    return WorkspaceService.list_members(db, user, workspace_id, page, page_size)


@router.post(
    "/{workspace_id}/members",
    response_model=MemberOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def add_member(
    workspace_id: uuid.UUID,
    payload: MemberCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MemberOut:
    return WorkspaceService.add_member(db, user, workspace_id, payload)


@router.patch(
    "/{workspace_id}/members/{member_user_id}",
    response_model=MemberOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_member(
    workspace_id: uuid.UUID,
    member_user_id: uuid.UUID,
    payload: MemberUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MemberOut:
    return WorkspaceService.update_member(db, user, workspace_id, member_user_id, payload)


@router.delete(
    "/{workspace_id}/members/{member_user_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def remove_member(
    workspace_id: uuid.UUID,
    member_user_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    WorkspaceService.remove_member(db, user, workspace_id, member_user_id)
    return Response(status_code=204)
