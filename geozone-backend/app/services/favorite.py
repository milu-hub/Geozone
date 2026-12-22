"""收藏服务（接口文档 13）：多态 target_type = object / route / region。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import Forbidden, NotFound
from app.models.enums import PermissionLevel
from app.models.user import Favorite, User
from app.repositories.favorite import FavoriteRepository
from app.repositories.navigation import RouteRepository
from app.repositories.object import ObjectRepository
from app.repositories.project import ProjectRepository
from app.repositories.region import RegionRepository
from app.schemas.common import Page
from app.schemas.favorite import FavoriteCreateRequest, FavoriteOut
from app.services.permission import PermissionService


def _favorite_out(favorite: Favorite, summary: dict[str, Any] | None) -> FavoriteOut:
    return FavoriteOut(
        target_type=favorite.target_type,
        target_id=favorite.target_id,
        created_at=favorite.created_at,
        summary=summary,
    )


def _require_project_view(db: Session, user: User, project_id: uuid.UUID) -> None:
    project = ProjectRepository.get(db, project_id)
    if project is None:
        raise NotFound("收藏目标不存在")
    PermissionService.require_project(db, project, user, PermissionLevel.VIEW.value)


def _require_target(
    db: Session, user: User, target_type: str, target_id: uuid.UUID
) -> None:
    """收藏目标必须存在且当前用户可查看；不存在 404，无权 403。"""
    if target_type == "object":
        obj = ObjectRepository.get(db, target_id)
        if obj is None or ProjectRepository.get(db, obj.project_id) is None:
            raise NotFound("收藏目标不存在")
        PermissionService.require_object(db, obj, user, PermissionLevel.VIEW.value)
        return
    if target_type == "route":
        route = RouteRepository.get(db, target_id)
        if route is None:
            raise NotFound("收藏目标不存在")
        _require_project_view(db, user, route.project_id)
        return
    region = RegionRepository.get(db, target_id)
    if region is None:
        raise NotFound("收藏目标不存在")
    _require_project_view(db, user, region.project_id)


def _target_summary(
    db: Session, user: User, target_type: str, target_id: uuid.UUID
) -> dict[str, Any] | None:
    """目标摘要；目标已删除或当前用户不可访问时返回 None。"""
    if target_type == "object":
        obj = ObjectRepository.get(db, target_id)
        if obj is None or ProjectRepository.get(db, obj.project_id) is None:
            return None
        if PermissionService.object_role(db, obj, user) is None:
            return None
        return {
            "id": str(obj.id),
            "name": obj.name,
            "project_id": str(obj.project_id),
            "floor_id": str(obj.floor_id) if obj.floor_id is not None else None,
        }
    if target_type == "route":
        route = RouteRepository.get(db, target_id)
        if route is None:
            return None
        try:
            _require_project_view(db, user, route.project_id)
        except (NotFound, Forbidden):
            return None
        return {
            "id": str(route.id),
            "name": route.name,
            "travel_mode": route.travel_mode,
            "project_id": str(route.project_id),
        }
    region = RegionRepository.get(db, target_id)
    if region is None:
        return None
    try:
        _require_project_view(db, user, region.project_id)
    except (NotFound, Forbidden):
        return None
    return {
        "id": str(region.id),
        "name": region.name,
        "project_id": str(region.project_id),
    }


class FavoriteService:
    @staticmethod
    def list_favorites(
        db: Session,
        user: User,
        target_type: str | None,
        *,
        page: int,
        page_size: int,
    ) -> Page[FavoriteOut]:
        rows, total = FavoriteRepository.list_for_user(
            db, user.id, target_type, page=page, page_size=page_size
        )
        items = [
            _favorite_out(row, _target_summary(db, user, row.target_type, row.target_id))
            for row in rows
        ]
        return Page(items=items, page=page, page_size=page_size, total=total)

    @staticmethod
    def create_favorite(
        db: Session, user: User, payload: FavoriteCreateRequest
    ) -> tuple[FavoriteOut, bool]:
        """返回 (收藏, 是否新建)；重复收藏幂等返回已存在记录（HTTP 200）。"""
        _require_target(db, user, payload.target_type, payload.target_id)
        existing = FavoriteRepository.get(
            db, user.id, payload.target_type, payload.target_id
        )
        if existing is not None:
            return (
                _favorite_out(
                    existing,
                    _target_summary(db, user, existing.target_type, existing.target_id),
                ),
                False,
            )
        favorite = Favorite(
            user_id=user.id,
            target_type=payload.target_type,
            target_id=payload.target_id,
        )
        FavoriteRepository.add(db, favorite)
        try:
            db.commit()
        except IntegrityError:
            # 并发重复提交：回滚后返回已存在记录
            db.rollback()
            existing = FavoriteRepository.get(
                db, user.id, payload.target_type, payload.target_id
            )
            if existing is None:
                raise
            return (
                _favorite_out(
                    existing,
                    _target_summary(db, user, existing.target_type, existing.target_id),
                ),
                False,
            )
        db.refresh(favorite)
        summary = _target_summary(db, user, favorite.target_type, favorite.target_id)
        return _favorite_out(favorite, summary), True

    @staticmethod
    def delete_favorite(
        db: Session, user: User, target_type: str, target_id: uuid.UUID
    ) -> None:
        """幂等删除：不存在时同样视为成功（204）。"""
        favorite = FavoriteRepository.get(db, user.id, target_type, target_id)
        if favorite is None:
            return
        FavoriteRepository.delete(db, favorite)
        db.commit()
