"""用户与刷新令牌数据访问（Step 3，接口 2.x / 3.x）。

约定：仓储层只做查询与挂载，**不提交事务**；事务边界由 services 负责（详细设计 4.1）。
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models.user import RefreshToken, User


class UserRepository:
    @staticmethod
    def get(db: Session, user_id: uuid.UUID) -> User | None:
        return db.scalar(select(User).where(User.id == user_id, User.deleted_at.is_(None)))

    @staticmethod
    def get_by_username(db: Session, username: str) -> User | None:
        return db.scalar(select(User).where(User.username == username, User.deleted_at.is_(None)))

    @staticmethod
    def get_by_email(db: Session, email: str) -> User | None:
        return db.scalar(select(User).where(User.email == email.lower(), User.deleted_at.is_(None)))

    @staticmethod
    def get_by_login(db: Session, login: str) -> User | None:
        """登录名或邮箱（邮箱按小写匹配）。"""
        return db.scalar(
            select(User).where(
                or_(User.username == login, User.email == login.lower()),
                User.deleted_at.is_(None),
            )
        )

    @staticmethod
    def add(db: Session, user: User) -> User:
        db.add(user)
        return user


class RefreshTokenRepository:
    @staticmethod
    def add(db: Session, token: RefreshToken) -> RefreshToken:
        db.add(token)
        return token

    @staticmethod
    def get_by_hash(db: Session, token_hash: str) -> RefreshToken | None:
        return db.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash))

    @staticmethod
    def get_by_hash_for_update(db: Session, token_hash: str) -> RefreshToken | None:
        """刷新时加行锁，避免并发刷新同一 token 造成竞态轮换。"""
        return db.scalar(
            select(RefreshToken)
            .where(RefreshToken.token_hash == token_hash)
            .with_for_update()
        )

    @staticmethod
    def revoke(token: RefreshToken, when: datetime) -> None:
        token.revoked_at = when

    @staticmethod
    def revoke_all_for_user(db: Session, user_id: uuid.UUID, when: datetime) -> int:
        """撤销该用户全部未撤销的 refresh token（登出全端 / 重放检测触发，详细设计 5.1）。"""
        result = db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=when)
        )
        return int(getattr(result, "rowcount", 0) or 0)
