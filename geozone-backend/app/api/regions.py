"""区域路由（接口文档 5.1~5.4）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.region import RegionCreateRequest, RegionOut, RegionUpdateRequest
from app.services.region import RegionService

router = APIRouter(tags=["regions"], dependencies=[Depends(rate_limit_global)])


@router.get("/api/v1/projects/{project_id}/regions", response_model=list[RegionOut])
def list_regions(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RegionOut]:
    return RegionService.list_regions(db, user, project_id)


@router.post(
    "/api/v1/projects/{project_id}/regions",
    response_model=RegionOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_region(
    project_id: uuid.UUID,
    payload: RegionCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RegionOut:
    return RegionService.create_region(db, user, project_id, payload)


@router.patch(
    "/api/v1/regions/{region_id}",
    response_model=RegionOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_region(
    region_id: uuid.UUID,
    payload: RegionUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RegionOut:
    return RegionService.update_region(db, user, region_id, payload)


@router.delete(
    "/api/v1/regions/{region_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_region(
    region_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    RegionService.delete_region(db, user, region_id)
    return Response(status_code=204)
