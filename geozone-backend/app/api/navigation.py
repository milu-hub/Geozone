"""导航与路线路由（接口文档 12.1~12.4）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.common import Page
from app.schemas.navigation import (
    NavigationHistoryItem,
    NavigationPlanRequest,
    NavigationPlanResponse,
    RouteCreateRequest,
    RouteOut,
    RouteUpdateRequest,
)
from app.services.navigation import (
    NavigationHistoryService,
    NavigationService,
    RouteService,
)

router = APIRouter(tags=["navigation"], dependencies=[Depends(rate_limit_global)])


@router.post("/api/v1/navigation/plan", response_model=NavigationPlanResponse)
def plan_route(
    payload: NavigationPlanRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NavigationPlanResponse:
    return NavigationService.plan(db, user, payload)


@router.get("/api/v1/projects/{project_id}/routes", response_model=list[RouteOut])
def list_routes(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RouteOut]:
    return RouteService.list_routes(db, user, project_id)


@router.post(
    "/api/v1/projects/{project_id}/routes",
    response_model=RouteOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_route(
    project_id: uuid.UUID,
    payload: RouteCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RouteOut:
    return RouteService.create_route(db, user, project_id, payload)


@router.patch(
    "/api/v1/routes/{route_id}",
    response_model=RouteOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_route(
    route_id: uuid.UUID,
    payload: RouteUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RouteOut:
    return RouteService.update_route(db, user, route_id, payload)


@router.delete(
    "/api/v1/routes/{route_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_route(
    route_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    RouteService.delete_route(db, user, route_id)
    return Response(status_code=204)


@router.get("/api/v1/navigation/history", response_model=Page[NavigationHistoryItem])
def list_navigation_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[NavigationHistoryItem]:
    return NavigationHistoryService.list_history(db, user, page, page_size)


@router.delete(
    "/api/v1/navigation/history/{history_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_navigation_history(
    history_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    NavigationHistoryService.delete_history(db, user, history_id)
    return Response(status_code=204)
