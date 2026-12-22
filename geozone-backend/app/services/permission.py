"""权限判定：工作空间角色基线 + 显式 ACL + 资源创建者（详细设计 7.2）。

级别序：view < edit < manage；工作空间角色映射：viewer=view, editor=edit, owner=manage。
结果缓存 auth:g:{ws}:perm:{hash}（TTL 5min，详细设计 6.2）：
- 缓存键含资源类型/资源 ID/用户 ID，按资源所属工作空间分片；
- 权限写入、成员角色变更、对象可见性/归属变更后按工作空间前缀失效（cache_invalidation）；
- Redis 不可用时读路径降级直查 DB。
"""

from __future__ import annotations

import hashlib
import uuid

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import Forbidden, NotFound
from app.core.redis import (
    PERMISSION_CACHE_TTL,
    cache_get,
    cache_set,
    permission_cache_key,
)
from app.models.enums import (
    ObjectStatus,
    PermissionLevel,
    ResourceType,
    Visibility,
    WorkspaceRole,
)
from app.models.governance import Permission
from app.models.map import MapLayer, MapObject, MapProject, Region
from app.models.user import User, Workspace
from app.repositories.permission import PermissionRepository, grantee_conditions
from app.repositories.project import ProjectRepository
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


_NONE_ROLE = "__none__"


def _role_cache_key(
    workspace_id: uuid.UUID,
    resource_type: str,
    resource_id: uuid.UUID,
    user_id: uuid.UUID,
) -> str:
    digest = hashlib.sha1(
        f"{resource_type}:{resource_id}:{user_id}".encode()
    ).hexdigest()[:24]
    return permission_cache_key(str(workspace_id), digest)


def _cached_role(key: str) -> tuple[bool, str | None]:
    raw = cache_get(key)
    if raw is None:
        return False, None
    if raw == _NONE_ROLE:
        return True, None
    if raw not in LEVEL_ROLE:
        return False, None
    return True, raw


def _store_role(key: str, role: str | None) -> None:
    cache_set(key, role if role is not None else _NONE_ROLE, PERMISSION_CACHE_TTL)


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
    def accessible_project_ids(db: Session, user_id: uuid.UUID) -> list[uuid.UUID]:
        """用户可访问的项目 ID（工作空间成员/创建者/显式 ACL），搜索与导航范围过滤复用。"""
        workspace_roles = PermissionService.user_workspace_roles(db, user_id)
        workspace_ids = list(workspace_roles)
        acl_project_ids = PermissionRepository.project_ids_shared_with_user(
            db, user_id, workspace_ids
        )
        return ProjectRepository.accessible_ids(db, user_id, workspace_ids, acl_project_ids)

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
        if not projects:
            return {}
        cache_keys = {
            project.id: _role_cache_key(
                project.workspace_id, ResourceType.PROJECT.value, project.id, user_id
            )
            for project in projects
        }
        result: dict[uuid.UUID, str] = {}
        misses: list[MapProject] = []
        for project in projects:
            hit, cached = _cached_role(cache_keys[project.id])
            if hit:
                if cached is not None:
                    result[project.id] = cached
            else:
                misses.append(project)
        if not misses:
            return result

        if workspace_roles is None:
            workspace_roles = PermissionService.user_workspace_roles(db, user_id)
        if acl_levels_map is None:
            acl_levels_map = PermissionRepository.project_levels_map(
                db,
                [project.id for project in misses],
                user_id,
                list(workspace_roles),
            )

        for project in misses:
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
            _store_role(cache_keys[project.id], role)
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

    # ---- 区域/图层权限（接口 16.x 分享；详细设计 7.2：显式 ACL → 项目 → 工作空间）----

    @staticmethod
    def region_role(db: Session, region: Region, user: User) -> str | None:
        """区域有效角色：显式 ACL（区域）+ 所属项目权限。"""
        project = ProjectRepository.get(db, region.project_id)
        cache_key = (
            _role_cache_key(
                project.workspace_id, ResourceType.REGION.value, region.id, user.id
            )
            if project is not None
            else None
        )
        if cache_key is not None:
            hit, cached = _cached_role(cache_key)
            if hit:
                return cached
        workspace_roles = PermissionService.user_workspace_roles(db, user.id)
        levels: list[str] = []
        if project is not None:
            role = PermissionService.project_roles(
                db, [project], user.id, workspace_roles=workspace_roles
            ).get(project.id)
            if role is not None:
                levels.append(_role_to_level(role))
        levels.extend(
            PermissionRepository.levels_map(
                db, ResourceType.REGION.value, [region.id], user.id, list(workspace_roles)
            ).get(region.id, [])
        )
        role = _best_role(levels)
        if cache_key is not None:
            _store_role(cache_key, role)
        return role

    @staticmethod
    def require_region(db: Session, region: Region, user: User, level: str) -> str:
        """要求对区域具备指定级别；返回有效角色，无权/级别不足 403。"""
        role = PermissionService.region_role(db, region, user)
        if role is None:
            raise Forbidden("无权访问该区域")
        if LEVEL_RANK[_role_to_level(role)] < LEVEL_RANK[level]:
            raise Forbidden("无权限执行此操作")
        return role

    @staticmethod
    def layer_role(db: Session, layer: MapLayer, user: User) -> str | None:
        """图层有效角色：显式 ACL（图层）+ 所属项目权限。"""
        project = ProjectRepository.get(db, layer.project_id)
        cache_key = (
            _role_cache_key(
                project.workspace_id, ResourceType.LAYER.value, layer.id, user.id
            )
            if project is not None
            else None
        )
        if cache_key is not None:
            hit, cached = _cached_role(cache_key)
            if hit:
                return cached
        workspace_roles = PermissionService.user_workspace_roles(db, user.id)
        levels: list[str] = []
        if project is not None:
            role = PermissionService.project_roles(
                db, [project], user.id, workspace_roles=workspace_roles
            ).get(project.id)
            if role is not None:
                levels.append(_role_to_level(role))
        levels.extend(
            PermissionRepository.levels_map(
                db, ResourceType.LAYER.value, [layer.id], user.id, list(workspace_roles)
            ).get(layer.id, [])
        )
        role = _best_role(levels)
        if cache_key is not None:
            _store_role(cache_key, role)
        return role

    @staticmethod
    def require_layer(db: Session, layer: MapLayer, user: User, level: str) -> str:
        """要求对图层具备指定级别；返回有效角色，无权/级别不足 403。"""
        role = PermissionService.layer_role(db, layer, user)
        if role is None:
            raise Forbidden("无权访问该图层")
        if LEVEL_RANK[_role_to_level(role)] < LEVEL_RANK[level]:
            raise Forbidden("无权限执行此操作")
        return role

    # ---- 对象权限（接口 8.x，详细设计 7.2 回溯链：object→layer/region→project→workspace）----

    @staticmethod
    def object_role(db: Session, obj: MapObject, user: User) -> str | None:
        """对象有效角色：owner / 显式 ACL（对象/区域/图层）/ 项目权限 / public+published。"""
        project = ProjectRepository.get(db, obj.project_id)
        cache_key = (
            _role_cache_key(
                project.workspace_id, ResourceType.OBJECT.value, obj.id, user.id
            )
            if project is not None
            else None
        )
        if cache_key is not None:
            hit, cached = _cached_role(cache_key)
            if hit:
                return cached
        workspace_roles = PermissionService.user_workspace_roles(db, user.id)
        levels: list[str] = []

        if obj.owner_id == user.id:
            levels.append(PermissionLevel.MANAGE.value)
        if (
            obj.visibility == Visibility.PUBLIC.value
            and obj.status == ObjectStatus.PUBLISHED.value
        ):
            levels.append(PermissionLevel.VIEW.value)

        if project is not None:
            project_roles = PermissionService.project_roles(
                db, [project], user.id, workspace_roles=workspace_roles
            )
            project_role = project_roles.get(project.id)
            if project_role is not None:
                levels.append(_role_to_level(project_role))

        workspace_ids = list(workspace_roles)
        levels.extend(
            PermissionRepository.levels_map(
                db, ResourceType.OBJECT.value, [obj.id], user.id, workspace_ids
            ).get(obj.id, [])
        )
        if obj.region_id is not None:
            levels.extend(
                PermissionRepository.levels_map(
                    db, ResourceType.REGION.value, [obj.region_id], user.id, workspace_ids
                ).get(obj.region_id, [])
            )
        if obj.layer_id is not None:
            levels.extend(
                PermissionRepository.levels_map(
                    db, ResourceType.LAYER.value, [obj.layer_id], user.id, workspace_ids
                ).get(obj.layer_id, [])
            )
        role = _best_role(levels)
        if cache_key is not None:
            _store_role(cache_key, role)
        return role

    @staticmethod
    def require_object(
        db: Session, obj: MapObject, user: User, level: str
    ) -> str:
        """要求对对象具备指定级别；返回有效角色，无权/级别不足 403。"""
        role = PermissionService.object_role(db, obj, user)
        if role is None:
            raise Forbidden("无权访问该对象")
        if LEVEL_RANK[_role_to_level(role)] < LEVEL_RANK[level]:
            raise Forbidden("无权限执行此操作")
        return role

    @staticmethod
    def accessible_object_condition(user_id: uuid.UUID, workspace_ids: list[uuid.UUID]):
        """无项目权限时的对象可见条件：owner/显式 ACL（对象/区域/图层）/ public+published。"""
        conditions = grantee_conditions(user_id, workspace_ids)

        def granted(resource_type: str):
            return select(Permission.resource_id).where(
                Permission.resource_type == resource_type,
                or_(*conditions),
            )

        return or_(
            MapObject.owner_id == user_id,
            and_(
                MapObject.visibility == Visibility.PUBLIC.value,
                MapObject.status == ObjectStatus.PUBLISHED.value,
            ),
            MapObject.id.in_(granted(ResourceType.OBJECT.value)),
            MapObject.region_id.in_(granted(ResourceType.REGION.value)),
            MapObject.layer_id.in_(granted(ResourceType.LAYER.value)),
        )
