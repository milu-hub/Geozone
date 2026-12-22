"""搜索路由（接口文档 11.1）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global
from app.models.user import User
from app.schemas.search import SearchResponse
from app.services.search import SearchService

router = APIRouter(tags=["search"], dependencies=[Depends(rate_limit_global)])


@router.get("/api/v1/search", response_model=SearchResponse)
def search(
    q: str | None = Query(None, max_length=128),
    scope: str | None = Query(None, max_length=64),
    type_: str | None = Query(None, alias="type", max_length=64),
    bbox: str | None = Query(None, max_length=128),
    attrs: list[str] | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SearchResponse:
    return SearchService.search(
        db,
        user,
        q=q,
        scope=scope,
        type_code=type_,
        bbox=bbox,
        attrs=attrs,
        page=page,
        page_size=page_size,
    )
