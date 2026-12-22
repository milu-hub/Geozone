"""收藏路由（接口文档 13）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.common import Page
from app.schemas.favorite import (
    FavoriteCreateRequest,
    FavoriteOut,
    TargetTypeLiteral,
)
from app.services.favorite import FavoriteService

router = APIRouter(tags=["favorites"], dependencies=[Depends(rate_limit_global)])


@router.get("/api/v1/favorites", response_model=Page[FavoriteOut])
def list_favorites(
    target_type: TargetTypeLiteral | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[FavoriteOut]:
    return FavoriteService.list_favorites(
        db, user, target_type, page=page, page_size=page_size
    )


@router.post(
    "/api/v1/favorites",
    response_model=FavoriteOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_favorite(
    payload: FavoriteCreateRequest,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FavoriteOut:
    out, created = FavoriteService.create_favorite(db, user, payload)
    if not created:
        response.status_code = 200
    return out


@router.delete(
    "/api/v1/favorites/{target_type}/{target_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_favorite(
    target_type: TargetTypeLiteral,
    target_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    FavoriteService.delete_favorite(db, user, target_type, target_id)
    return Response(status_code=204)
