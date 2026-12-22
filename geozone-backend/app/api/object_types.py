"""对象类型与字段定义路由（接口文档 7.1~7.4）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.object_type import (
    ObjectTypeCreateRequest,
    ObjectTypeOut,
    ObjectTypeUpdateRequest,
)
from app.services.object_type import ObjectTypeService

router = APIRouter(tags=["object-types"], dependencies=[Depends(rate_limit_global)])


@router.get(
    "/api/v1/projects/{project_id}/object-types", response_model=list[ObjectTypeOut]
)
def list_object_types(
    project_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObjectTypeOut]:
    return ObjectTypeService.list_project_types(db, user, project_id)


@router.post(
    "/api/v1/projects/{project_id}/object-types",
    response_model=ObjectTypeOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_object_type(
    project_id: uuid.UUID,
    payload: ObjectTypeCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectTypeOut:
    return ObjectTypeService.create_type(db, user, project_id, payload)


@router.get("/api/v1/object-types/platform", response_model=list[ObjectTypeOut])
def list_platform_object_types(
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObjectTypeOut]:
    return ObjectTypeService.list_platform_types(db)


@router.patch(
    "/api/v1/object-types/{type_id}",
    response_model=ObjectTypeOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_object_type(
    type_id: uuid.UUID,
    payload: ObjectTypeUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectTypeOut:
    return ObjectTypeService.update_type(db, user, type_id, payload)


@router.delete(
    "/api/v1/object-types/{type_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_object_type(
    type_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    ObjectTypeService.delete_type(db, user, type_id)
    return Response(status_code=204)
