"""图层路由（接口文档 6.1~6.5）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.layer import (
    LayerCreateRequest,
    LayerOrderRequest,
    LayerOut,
    LayerUpdateRequest,
)
from app.services.layer import LayerService

router = APIRouter(tags=["layers"], dependencies=[Depends(rate_limit_global)])


@router.get("/api/v1/projects/{project_id}/layers", response_model=list[LayerOut])
def list_layers(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[LayerOut]:
    return LayerService.list_layers(db, user, project_id)


@router.post(
    "/api/v1/projects/{project_id}/layers",
    response_model=LayerOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_layer(
    project_id: uuid.UUID,
    payload: LayerCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LayerOut:
    return LayerService.create_layer(db, user, project_id, payload)


@router.patch(
    "/api/v1/layers/{layer_id}",
    response_model=LayerOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_layer(
    layer_id: uuid.UUID,
    payload: LayerUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> LayerOut:
    return LayerService.update_layer(db, user, layer_id, payload)


@router.put(
    "/api/v1/layers/{layer_id}/order",
    response_model=list[LayerOut],
    dependencies=[Depends(rate_limit_write)],
)
def reorder_layer(
    layer_id: uuid.UUID,
    payload: LayerOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[LayerOut]:
    return LayerService.reorder_layer(db, user, layer_id, payload)


@router.delete(
    "/api/v1/layers/{layer_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_layer(
    layer_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    LayerService.delete_layer(db, user, layer_id)
    return Response(status_code=204)
