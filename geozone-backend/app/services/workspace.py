"""工作空间服务：空间列表/创建、成员管理（接口 4.9~4.12）。"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import (
    Forbidden,
    GranteeNotFound,
    NotFound,
    PermissionRedundant,
    ValidationFailed,
)
from app.models.enums import WorkspaceRole, WorkspaceType
from app.models.user import User, Workspace, WorkspaceMember
from app.repositories.user import UserRepository
from app.repositories.workspace import WorkspaceMemberRepository, WorkspaceRepository
from app.schemas.common import Page
from app.schemas.workspace import (
    MemberCreateRequest,
    MemberOut,
    MemberUpdateRequest,
    WorkspaceCreateRequest,
    WorkspaceOut,
)
from app.services.cache_invalidation import invalidate_workspace_permission_cache


def _get_workspace(db: Session, workspace_id: uuid.UUID) -> Workspace:
    workspace = WorkspaceRepository.get(db, workspace_id)
    if workspace is None:
        raise NotFound("工作空间不存在")
    return workspace


def _role_or_forbidden(db: Session, workspace: Workspace, user_id: uuid.UUID) -> str:
    role = WorkspaceRepository.role_of(db, workspace, user_id)
    if role is None:
        raise Forbidden("无权访问该空间")
    return role


def _require_owner(db: Session, workspace: Workspace, user_id: uuid.UUID) -> None:
    role = _role_or_forbidden(db, workspace, user_id)
    if role != WorkspaceRole.OWNER.value:
        raise Forbidden("仅空间所有者可执行此操作")


def _require_team(workspace: Workspace) -> None:
    if workspace.type != WorkspaceType.TEAM.value:
        raise ValidationFailed("个人空间不支持成员管理")


def _member_out(member: WorkspaceMember, target: User) -> MemberOut:
    return MemberOut(
        user_id=target.id,
        username=target.username,
        nickname=target.nickname,
        role=member.role,
        created_at=member.created_at,
    )


def _paginate(items: list, page: int, page_size: int) -> list:
    start = (page - 1) * page_size
    return items[start : start + page_size]


class WorkspaceService:
    @staticmethod
    def list_workspaces(db: Session, user: User, page: int, page_size: int) -> Page[WorkspaceOut]:
        workspaces = WorkspaceRepository.list_for_user(db, user.id)
        items = [
            WorkspaceOut(
                id=workspace.id,
                name=workspace.name,
                type=workspace.type,
                role=_role_or_forbidden(db, workspace, user.id),
                member_count=WorkspaceRepository.member_count(db, workspace),
                created_at=workspace.created_at,
            )
            for workspace in _paginate(list(workspaces), page, page_size)
        ]
        return Page(items=items, page=page, page_size=page_size, total=len(workspaces))

    @staticmethod
    def create_team(db: Session, user: User, payload: WorkspaceCreateRequest) -> WorkspaceOut:
        """创建团队空间：创建者为 owner，同时写入 workspace_members。"""
        workspace = Workspace(
            name=payload.name,
            type=WorkspaceType.TEAM.value,
            owner_id=user.id,
        )
        WorkspaceRepository.add(db, workspace)
        db.flush()
        WorkspaceMemberRepository.add(
            db,
            WorkspaceMember(
                workspace_id=workspace.id,
                user_id=user.id,
                role=WorkspaceRole.OWNER.value,
            ),
        )
        db.commit()
        return WorkspaceOut(
            id=workspace.id,
            name=workspace.name,
            type=workspace.type,
            role=WorkspaceRole.OWNER.value,
            member_count=WorkspaceRepository.member_count(db, workspace),
            created_at=workspace.created_at,
        )

    @staticmethod
    def list_members(
        db: Session,
        user: User,
        workspace_id: uuid.UUID,
        page: int,
        page_size: int,
    ) -> Page[MemberOut]:
        workspace = _get_workspace(db, workspace_id)
        _role_or_forbidden(db, workspace, user.id)

        if workspace.type == WorkspaceType.TEAM.value:
            rows = WorkspaceMemberRepository.list_with_users(db, workspace.id)
            items = [_member_out(member, target) for member, target in rows]
        else:
            # 个人空间无 workspace_members 行，成员即所有者本人
            owner = UserRepository.get(db, workspace.owner_id)
            items = []
            if owner is not None:
                items.append(
                    MemberOut(
                        user_id=owner.id,
                        username=owner.username,
                        nickname=owner.nickname,
                        role=WorkspaceRole.OWNER.value,
                        created_at=workspace.created_at,
                    )
                )

        total = len(items)
        return Page(
            items=_paginate(items, page, page_size),
            page=page,
            page_size=page_size,
            total=total,
        )

    @staticmethod
    def add_member(
        db: Session,
        user: User,
        workspace_id: uuid.UUID,
        payload: MemberCreateRequest,
    ) -> MemberOut:
        workspace = _get_workspace(db, workspace_id)
        _require_owner(db, workspace, user.id)
        _require_team(workspace)

        target = UserRepository.get_by_login(db, payload.username_or_email.strip())
        if target is None:
            raise GranteeNotFound("用户不存在")
        if (
            target.id == workspace.owner_id
            or WorkspaceMemberRepository.get(db, workspace.id, target.id) is not None
        ):
            raise PermissionRedundant("该用户已是空间成员")

        member = WorkspaceMember(
            workspace_id=workspace.id,
            user_id=target.id,
            role=payload.role,
        )
        WorkspaceMemberRepository.add(db, member)
        db.commit()
        invalidate_workspace_permission_cache(workspace.id)
        return _member_out(member, target)

    @staticmethod
    def update_member(
        db: Session,
        user: User,
        workspace_id: uuid.UUID,
        member_user_id: uuid.UUID,
        payload: MemberUpdateRequest,
    ) -> MemberOut:
        workspace = _get_workspace(db, workspace_id)
        _require_owner(db, workspace, user.id)
        _require_team(workspace)

        if member_user_id == workspace.owner_id:
            raise ValidationFailed("空间所有者角色不可变更")
        member = WorkspaceMemberRepository.get(db, workspace.id, member_user_id)
        if member is None:
            raise NotFound("成员不存在")
        target = UserRepository.get(db, member_user_id)
        if target is None:
            raise NotFound("成员不存在")

        member.role = payload.role
        db.commit()
        invalidate_workspace_permission_cache(workspace.id)
        return _member_out(member, target)

    @staticmethod
    def remove_member(
        db: Session,
        user: User,
        workspace_id: uuid.UUID,
        member_user_id: uuid.UUID,
    ) -> None:
        workspace = _get_workspace(db, workspace_id)
        _require_owner(db, workspace, user.id)
        _require_team(workspace)

        if member_user_id == workspace.owner_id:
            raise ValidationFailed("空间所有者不可移除")
        member = WorkspaceMemberRepository.get(db, workspace.id, member_user_id)
        if member is None:
            raise NotFound("成员不存在")

        WorkspaceMemberRepository.delete(db, member)
        db.commit()
        # 成员移除后其工作空间角色失效，按空间清理权限结果缓存（详细设计 6.2 / 7.2）
        invalidate_workspace_permission_cache(workspace.id)
