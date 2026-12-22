"""工作空间与成员数据访问（Step 3，接口 4.9~4.12）。

约定：仓储层只做查询与挂载，不提交事务；事务边界由 services 负责。
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.enums import WorkspaceRole, WorkspaceType
from app.models.user import User, Workspace, WorkspaceMember


class WorkspaceRepository:
    @staticmethod
    def get(db: Session, workspace_id: uuid.UUID) -> Workspace | None:
        return db.get(Workspace, workspace_id)

    @staticmethod
    def add(db: Session, workspace: Workspace) -> Workspace:
        db.add(workspace)
        return workspace

    @staticmethod
    def personal_for_user(db: Session, user_id: uuid.UUID) -> Workspace | None:
        """个人空间：每个用户注册时自动创建（type=personal, owner=用户）。"""
        return db.scalar(
            select(Workspace).where(
                Workspace.owner_id == user_id,
                Workspace.type == WorkspaceType.PERSONAL.value,
            )
        )

    @staticmethod
    def list_for_user(db: Session, user_id: uuid.UUID) -> list[Workspace]:
        """用户可访问的空间：自己创建的（个人+团队 owner）+ 作为成员加入的团队空间。"""
        stmt = (
            select(Workspace)
            .outerjoin(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(or_(Workspace.owner_id == user_id, WorkspaceMember.user_id == user_id))
            .distinct()
            .order_by(Workspace.created_at)
        )
        return list(db.scalars(stmt))

    @staticmethod
    def member_count(db: Session, workspace: Workspace) -> int:
        """团队空间 = workspace_members 行数（创建者亦写入成员表）；个人空间恒为 1。"""
        if workspace.type == WorkspaceType.PERSONAL.value:
            return 1
        count = db.scalar(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(WorkspaceMember.workspace_id == workspace.id)
        )
        return int(count or 0)

    @staticmethod
    def role_of(db: Session, workspace: Workspace, user_id: uuid.UUID) -> str | None:
        """用户在某空间的角色：owner（创建者）/ editor / viewer；无权限返回 None。"""
        if workspace.owner_id == user_id:
            return WorkspaceRole.OWNER.value
        return db.scalar(
            select(WorkspaceMember.role).where(
                WorkspaceMember.workspace_id == workspace.id,
                WorkspaceMember.user_id == user_id,
            )
        )


class WorkspaceMemberRepository:
    @staticmethod
    def get(db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID) -> WorkspaceMember | None:
        return db.get(WorkspaceMember, (workspace_id, user_id))

    @staticmethod
    def add(db: Session, member: WorkspaceMember) -> WorkspaceMember:
        db.add(member)
        return member

    @staticmethod
    def delete(db: Session, member: WorkspaceMember) -> None:
        db.delete(member)

    @staticmethod
    def list_with_users(db: Session, workspace_id: uuid.UUID) -> list[tuple[WorkspaceMember, User]]:
        """成员列表（按加入时间），连表带出用户基础信息。"""
        rows = db.execute(
            select(WorkspaceMember, User)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id == workspace_id)
            .order_by(WorkspaceMember.created_at)
        ).all()
        return [(member, user) for member, user in rows]
