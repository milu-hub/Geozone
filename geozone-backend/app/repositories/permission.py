"""多态 ACL 数据访问（详细设计 3.3.4 / 7.2）。"""

from __future__ import annotations

import uuid
from collections import defaultdict

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models.enums import GranteeType, ResourceType
from app.models.governance import Permission
from app.models.user import User, Workspace


def grantee_conditions(user_id: uuid.UUID, workspace_ids: list[uuid.UUID]) -> list:
    """匹配授权给该用户、其所属空间或 public 的 ACL 条件。"""
    conditions = [
        and_(
            Permission.grantee_type == GranteeType.USER.value,
            Permission.grantee_id == user_id,
        ),
        Permission.grantee_type == GranteeType.PUBLIC.value,
    ]
    if workspace_ids:
        conditions.append(
            and_(
                Permission.grantee_type == GranteeType.WORKSPACE.value,
                Permission.grantee_id.in_(workspace_ids),
            )
        )
    return conditions


# 兼容旧内部命名
_grantee_conditions = grantee_conditions


class PermissionRepository:
    @staticmethod
    def levels_map(
        db: Session,
        resource_type: str,
        resource_ids: list[uuid.UUID],
        user_id: uuid.UUID,
        workspace_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[str]]:
        """批量查询用户（或其空间/公开）对若干资源的显式 ACL 级别。"""
        if not resource_ids:
            return {}
        rows = db.execute(
            select(Permission.resource_id, Permission.level).where(
                Permission.resource_type == resource_type,
                Permission.resource_id.in_(resource_ids),
                or_(*grantee_conditions(user_id, workspace_ids)),
            )
        ).all()
        result: dict[uuid.UUID, list[str]] = defaultdict(list)
        for resource_id, level in rows:
            result[resource_id].append(level)
        return result

    @staticmethod
    def project_levels_map(
        db: Session,
        project_ids: list[uuid.UUID],
        user_id: uuid.UUID,
        workspace_ids: list[uuid.UUID],
    ) -> dict[uuid.UUID, list[str]]:
        return PermissionRepository.levels_map(
            db, ResourceType.PROJECT.value, project_ids, user_id, workspace_ids
        )

    @staticmethod
    def project_ids_shared_with_user(
        db: Session,
        user_id: uuid.UUID,
        workspace_ids: list[uuid.UUID],
    ) -> list[uuid.UUID]:
        """通过显式 ACL（授权给用户/其所属空间/public）可访问的项目 ID。"""
        rows = db.scalars(
            select(Permission.resource_id)
            .where(
                Permission.resource_type == ResourceType.PROJECT.value,
                or_(*grantee_conditions(user_id, workspace_ids)),
            )
            .distinct()
        ).all()
        return list(rows)

    # ---- ACL CRUD（接口 16.x）----

    @staticmethod
    def list_for_resource(
        db: Session, resource_type: str, resource_id: uuid.UUID
    ) -> list[Permission]:
        stmt = (
            select(Permission)
            .where(
                Permission.resource_type == resource_type,
                Permission.resource_id == resource_id,
            )
            .order_by(Permission.created_at, Permission.id)
        )
        return list(db.scalars(stmt))

    @staticmethod
    def get(db: Session, permission_id: uuid.UUID) -> Permission | None:
        return db.get(Permission, permission_id)

    @staticmethod
    def find_duplicate(
        db: Session,
        resource_type: str,
        resource_id: uuid.UUID,
        grantee_type: str,
        grantee_id: uuid.UUID | None,
        level: str,
    ) -> Permission | None:
        """按完整唯一键查重；PostgreSQL 唯一约束对 NULL 不判等，public 授权需显式查重。"""
        grantee_cond = (
            Permission.grantee_id.is_(None)
            if grantee_id is None
            else Permission.grantee_id == grantee_id
        )
        return db.scalar(
            select(Permission).where(
                Permission.resource_type == resource_type,
                Permission.resource_id == resource_id,
                Permission.grantee_type == grantee_type,
                grantee_cond,
                Permission.level == level,
            )
        )

    @staticmethod
    def add(db: Session, permission: Permission) -> Permission:
        db.add(permission)
        return permission

    @staticmethod
    def delete(db: Session, permission: Permission) -> None:
        db.delete(permission)

    @staticmethod
    def grantee_names(
        db: Session,
        user_ids: set[uuid.UUID],
        workspace_ids: set[uuid.UUID],
    ) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, str]]:
        """批量查询授权对象的展示名（用户昵称 / 工作空间名）。"""
        user_names: dict[uuid.UUID, str] = {}
        if user_ids:
            rows = db.execute(
                select(User.id, User.nickname).where(User.id.in_(user_ids))
            ).all()
            user_names = {row[0]: str(row[1]) for row in rows}
        workspace_names: dict[uuid.UUID, str] = {}
        if workspace_ids:
            rows = db.execute(
                select(Workspace.id, Workspace.name).where(Workspace.id.in_(workspace_ids))
            ).all()
            workspace_names = {row[0]: str(row[1]) for row in rows}
        return user_names, workspace_names
