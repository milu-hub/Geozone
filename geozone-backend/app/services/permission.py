"""权限判定：工作空间角色基线 + 显式 ACL + 资源创建者（详细设计 7.2）。

级别序：view < edit < manage；工作空间角色映射：viewer=view, editor=edit, owner=manage。
结果未做 Redis 缓存（permissions 写接口尚未落地，避免缓存失效链路不完整时出现脏权限）。
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import Forbidden, NotFound
from app.models.enums import PermissionLevel, WorkspaceRole
from app.models.map import MapProject
from app.models.user import User, Workspace
from app.repositories.permission import PermissionRepository
from app.repositories.workspace import WorkspaceRepository

LEVEL_RANK: dict[str, int] = {
    PermissionLevel.VIEW.value: 1,
    PermissionLevel.EDIT.value: 2,
    PermissionLevel.MANAGE.value: 3,
}
ROLE_LEVEL: dict[str, str] = {
    WorkspaceRole.OWNER.value: PermissionLevel.MANAGE.value,
    WorkspaceRole.EDITOR.value: PermissionLevel.EDIT.value,
    WorkspaceRole.VIEWER.value: PermissionLevel.VIEW.value,
}
LEVEL_ROLE: dict[str, str] = {
    PermissionLevel.MANAGE.value: WorkspaceRole.OWNER.value,
    PermissionLevel.EDIT.value: WorkspaceRole.EDITOR.value,
    PermissionLevel.VIEW.value: WorkspaceRole.VIEWER.value,
}


def _role_to_level(role: str) -> str:
    return ROLE_LEVEL[role]


def _best_role(levels: list[str]) -> str | None:
    if not levels:
        return None
    best = max(levels, key=lambda level: LEVEL_RANK[level])
    return LEVEL_ROLE[best]


class PermissionService:
    @staticmethod
    def user_workspace_roles(db: Session, user_id: uuid.UUID) -> dict[uuid.UUID, str]:
        """用户可访问的工作空间 → 角色（owner/editor/viewer）。"""
        roles: dict[uuid.UUID, str] = {}
        for workspace in WorkspaceRepository.list_for_user(db, user_id):
            role = WorkspaceRepository.role_of(db, workspace, user_id)
            if role is not None:
                roles[workspace.id] = role
        return roles

    @staticmethod
    def require_workspace(
        db: Session,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
        level: str,
    ) -> Workspace:
        """要求对工作空间具备指定级别；不存在 404，无权/级别不足 403。"""
        workspace = WorkspaceRepository.get(db, workspace_id)
        if workspace is None:
            raise NotFound("工作空间不存在")
        role = WorkspaceRepository.role_of(db, workspace, user_id)
        if role is None:
            raise Forbidden("无权访问该空间")
        if LEVEL_RANK[_role_to_level(role)] < LEVEL_RANK[level]:
            raise Forbidden("无权限执行此操作")
        return workspace

    @staticmethod
    def project_roles(
        db: Session,
        projects: list[MapProject],
        user_id: uuid.UUID,
        *,
        workspace_roles: dict[uuid.UUID, str] | None = None,
        acl_levels_map: dict[uuid.UUID, list[str]] | None = None,
    ) -> dict[uuid.UUID, str]:
        """批量计算用户在项目上的有效角色（owner/editor/viewer），无权限的项目不返回。"""
        if workspace_roles is None:
            workspace_roles = PermissionService.user_workspace_roles(db, user_id)
        if acl_levels_map is None:
            acl_levels_map = PermissionRepository.project_levels_map(
                db,
                [project.id for project in projects],
                user_id,
                list(workspace_roles),
            )

        result: dict[uuid.UUID, str] = {}
        for project in projects:
            levels: list[str] = []
            if project.created_by == user_id:
                levels.append(PermissionLevel.MANAGE.value)
            workspace_role = workspace_roles.get(project.workspace_id)
            if workspace_role is not None:
                levels.append(_role_to_level(workspace_role))
            levels.extend(acl_levels_map.get(project.id, []))
            role = _best_role(levels)
            if role is not None:
                result[project.id] = role
        return result

    @staticmethod
    def require_project(
        db: Session,
        project: MapProject,
        user: User,
        level: str,
    ) -> str:
        """要求对项目具备指定级别；返回有效角色，无权/级别不足 403。"""
        roles = PermissionService.project_roles(db, [project], user.id)
        role = roles.get(project.id)
        if role is None:
            raise Forbidden("无权访问该项目")
        if LEVEL_RANK[_role_to_level(role)] < LEVEL_RANK[level]:
            raise Forbidden("无权限执行此操作")
        return role
