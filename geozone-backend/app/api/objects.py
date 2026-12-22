"""地图对象路由（接口文档 8.1~8.7）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.object import (
    ObjectChunkOut,
    ObjectCreateRequest,
    ObjectHistoryItem,
    ObjectOut,
    ObjectUpdateRequest,
)
from app.services.object import ObjectService

router = APIRouter(tags=["objects"], dependencies=[Depends(rate_limit_global)])


@router.get("/api/v1/projects/{project_id}/objects", response_model=ObjectChunkOut)
def list_objects(
    project_id: uuid.UUID,
    response: Response,
    bbox: str | None = Query(None),
    floor_id: uuid.UUID | None = Query(None),
    type_: str | None = Query(None, alias="type"),
    layer_id: uuid.UUID | None = Query(None),
    region_id: uuid.UUID | None = Query(None),
    q: str | None = Query(None, max_length=128),
    updated_since: str | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    if_none_match: str | None = Header(None, alias="If-None-Match"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    chunk, etag, total, not_modified = ObjectService.list_objects(
        db,
        user,
        project_id,
        bbox=bbox,
        floor_id=floor_id,
        type_value=type_,
        layer_id=layer_id,
        region_id=region_id,
        q=q,
        updated_since=updated_since,
        page=page,
        page_size=page_size,
        if_none_match=if_none_match,
    )
    headers = {"ETag": etag, "X-Total-Count": str(total)}
    if not_modified:
        return Response(status_code=304, headers=headers)
    response.headers["ETag"] = etag
    response.headers["X-Total-Count"] = str(total)
    return chunk


@router.post(
    "/api/v1/projects/{project_id}/objects",
    response_model=ObjectOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_object(
    project_id: uuid.UUID,
    payload: ObjectCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectOut:
    return ObjectService.create_object(db, user, project_id, payload)


@router.get("/api/v1/objects/{object_id}", response_model=ObjectOut)
def get_object(
    object_id: uuid.UUID,
    response: Response,
    if_none_match: str | None = Header(None, alias="If-None-Match"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    out, etag = ObjectService.get_object(db, user, object_id)
    if if_none_match and etag in [part.strip() for part in if_none_match.split(",")]:
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    return out


@router.patch(
    "/api/v1/objects/{object_id}",
    response_model=ObjectOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_object(
    object_id: uuid.UUID,
    payload: ObjectUpdateRequest,
    x_lock_token: str | None = Header(None, alias="X-Lock-Token"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectOut:
    return ObjectService.update_object(db, user, object_id, payload, lock_token=x_lock_token)


@router.delete(
    "/api/v1/objects/{object_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_object(
    object_id: uuid.UUID,
    x_lock_token: str | None = Header(None, alias="X-Lock-Token"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    ObjectService.delete_object(db, user, object_id, lock_token=x_lock_token)
    return Response(status_code=204)


@router.get("/api/v1/objects/{object_id}/history", response_model=list[ObjectHistoryItem])
def list_object_history(
    object_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ObjectHistoryItem]:
    return ObjectService.list_history(db, user, object_id)


@router.post(
    "/api/v1/objects/{object_id}/restore/{version}",
    response_model=ObjectOut,
    dependencies=[Depends(rate_limit_write)],
)
def restore_object(
    object_id: uuid.UUID,
    version: int,
    x_lock_token: str | None = Header(None, alias="X-Lock-Token"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectOut:
    return ObjectService.restore_object(
        db, user, object_id, version, lock_token=x_lock_token
    )
