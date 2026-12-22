"""分享与权限 ACL 服务（接口 16.1~16.3，详细设计 3.3.4 / 7.2）。

权限判定复用 PermissionService（实时查库，不做结果缓存）；写入立即生效。
"""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    GranteeNotFound,
    NotFound,
    PermissionRedundant,
    ValidationFailed,
)
from app.models.enums import GranteeType, PermissionLevel, ResourceType
from app.models.governance import Permission
from app.models.map import MapLayer, MapObject, MapProject, Region
from app.models.user import User
from app.repositories.layer import LayerRepository
from app.repositories.object import ObjectRepository
from app.repositories.permission import PermissionRepository
from app.repositories.project import ProjectRepository
from app.repositories.region import RegionRepository
from app.repositories.user import UserRepository
from app.repositories.workspace import WorkspaceRepository
from app.schemas.permission import PermissionCreateRequest, PermissionOut
from app.services.cache_invalidation import invalidate_workspace_permission_cache
from app.services.permission import PermissionService

logger = logging.getLogger("geozone.permission")

Resource = MapProject | Region | MapLayer | MapObject


def _to_out(
    permission: Permission,
    user_names: dict[uuid.UUID, str],
    workspace_names: dict[uuid.UUID, str],
) -> PermissionOut:
    grantee_name: str | None = None
    if permission.grantee_id is not None:
        if permission.grantee_type == GranteeType.USER.value:
            grantee_name = user_names.get(permission.grantee_id)
        elif permission.grantee_type == GranteeType.WORKSPACE.value:
            grantee_name = workspace_names.get(permission.grantee_id)
    return PermissionOut(
        id=permission.id,
        resource_type=permission.resource_type,
        resource_id=permission.resource_id,
        grantee_type=permission.grantee_type,
        grantee_id=permission.grantee_id,
        grantee_name=grantee_name,
        level=permission.level,
        created_by=permission.created_by,
        created_at=permission.created_at,
    )


def _resolve_resource(
    db: Session, resource_type: str, resource_id: uuid.UUID
) -> Resource:
    resource: Resource | None
    if resource_type == ResourceType.PROJECT.value:
        resource = ProjectRepository.get(db, resource_id)
    elif resource_type == ResourceType.REGION.value:
        resource = RegionRepository.get(db, resource_id)
    elif resource_type == ResourceType.LAYER.value:
        resource = LayerRepository.get(db, resource_id)
    elif resource_type == ResourceType.OBJECT.value:
        resource = ObjectRepository.get(db, resource_id)
    else:
        resource = None
    if resource is None:
        raise NotFound("资源不存在")
    return resource


def _require_manage(db: Session, user: User, resource: Resource) -> None:
    level = PermissionLevel.MANAGE.value
    if isinstance(resource, MapProject):
        PermissionService.require_project(db, resource, user, level)
    elif isinstance(resource, Region):
        PermissionService.require_region(db, resource, user, level)
    elif isinstance(resource, MapLayer):
        PermissionService.require_layer(db, resource, user, level)
    else:
        PermissionService.require_object(db, resource, user, level)


def _resource_workspace_id(db: Session, resource: Resource) -> uuid.UUID | None:
    if isinstance(resource, MapProject):
        return resource.workspace_id
    project = ProjectRepository.get(db, resource.project_id)
    return project.workspace_id if project is not None else None


def _names_for(
    db: Session, permissions: list[Permission]
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, str]]:
    user_ids = {
        p.grantee_id
        for p in permissions
        if p.grantee_type == GranteeType.USER.value and p.grantee_id is not None
    }
    workspace_ids = {
        p.grantee_id
        for p in permissions
        if p.grantee_type == GranteeType.WORKSPACE.value and p.grantee_id is not None
    }
    return PermissionRepository.grantee_names(db, user_ids, workspace_ids)


class SharingService:
    @staticmethod
    def list_permissions(
        db: Session,
        user: User,
        resource_type: str,
        resource_id: uuid.UUID,
    ) -> list[PermissionOut]:
        resource = _resolve_resource(db, resource_type, resource_id)
        _require_manage(db, user, resource)
        permissions = PermissionRepository.list_for_resource(
            db, resource_type, resource_id
        )
        user_names, workspace_names = _names_for(db, permissions)
        return [_to_out(p, user_names, workspace_names) for p in permissions]

    @staticmethod
    def grant_permission(
        db: Session,
        user: User,
        resource_type: str,
        resource_id: uuid.UUID,
        payload: PermissionCreateRequest,
    ) -> PermissionOut:
        resource = _resolve_resource(db, resource_type, resource_id)
        _require_manage(db, user, resource)

        grantee_id: uuid.UUID | None = None
        grantee_name: str | None = None
        if payload.grantee_type == GranteeType.PUBLIC.value:
            if payload.grantee_id is not None:
                raise ValidationFailed("public 授权不能指定 grantee_id")
        elif payload.grantee_type == GranteeType.USER.value:
            if payload.grantee_id is None:
                raise ValidationFailed("缺少 grantee_id")
            grantee_id = payload.grantee_id
            grantee = UserRepository.get(db, grantee_id)
            if grantee is None:
                raise GranteeNotFound("授权用户不存在")
            grantee_name = grantee.nickname
        elif payload.grantee_type == GranteeType.WORKSPACE.value:
            if payload.grantee_id is None:
                raise ValidationFailed("缺少 grantee_id")
            grantee_id = payload.grantee_id
            workspace = WorkspaceRepository.get(db, grantee_id)
            if workspace is None:
                raise GranteeNotFound("授权工作空间不存在")
            grantee_name = workspace.name
        else:
            raise ValidationFailed("不支持的授权对象类型")

        duplicate = PermissionRepository.find_duplicate(
            db,
            resource_type,
            resource_id,
            payload.grantee_type,
            grantee_id,
            payload.level,
        )
        if duplicate is not None:
            raise PermissionRedundant(
                details={
                    "resource_type": resource_type,
                    "resource_id": str(resource_id),
                    "grantee_type": payload.grantee_type,
                    "grantee_id": str(grantee_id) if grantee_id else None,
                    "level": payload.level,
                }
            )

        permission = Permission(
            resource_type=resource_type,
            resource_id=resource_id,
            grantee_type=payload.grantee_type,
            grantee_id=grantee_id,
            level=payload.level,
            created_by=user.id,
        )
        try:
            PermissionRepository.add(db, permission)
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise PermissionRedundant() from exc
        db.refresh(permission)
        workspace_id = _resource_workspace_id(db, resource)
        if workspace_id is not None:
            invalidate_workspace_permission_cache(workspace_id)
        logger.info(
            "acl grant permission_id=%s resource=%s/%s grantee=%s:%s level=%s by=%s",
            permission.id,
            resource_type,
            resource_id,
            payload.grantee_type,
            grantee_id,
            payload.level,
            user.id,
        )
        user_names = (
            {grantee_id: grantee_name}
            if grantee_id is not None
            and grantee_name is not None
            and payload.grantee_type == GranteeType.USER.value
            else {}
        )
        workspace_names = (
            {grantee_id: grantee_name}
            if grantee_id is not None
            and grantee_name is not None
            and payload.grantee_type == GranteeType.WORKSPACE.value
            else {}
        )
        return _to_out(permission, user_names, workspace_names)

    @staticmethod
    def revoke_permission(
        db: Session,
        user: User,
        permission_id: uuid.UUID,
    ) -> None:
        permission = PermissionRepository.get(db, permission_id)
        if permission is None:
            raise NotFound("权限不存在")
        resource = _resolve_resource(
            db, permission.resource_type, permission.resource_id
        )
        _require_manage(db, user, resource)
        PermissionRepository.delete(db, permission)
        db.commit()
        workspace_id = _resource_workspace_id(db, resource)
        if workspace_id is not None:
            invalidate_workspace_permission_cache(workspace_id)
        logger.info(
            "acl revoke permission_id=%s resource=%s/%s grantee=%s:%s level=%s by=%s",
            permission_id,
            permission.resource_type,
            permission.resource_id,
            permission.grantee_type,
            permission.grantee_id,
            permission.level,
            user.id,
        )
