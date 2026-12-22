"""室内模块路由（接口文档 9.1~9.6、10.1~10.6）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.indoor import (
    BuildingCreateRequest,
    BuildingOut,
    ConnectionCreateRequest,
    ConnectionOut,
    ConnectionUpdateRequest,
    ConnectorCreateRequest,
    ConnectorOut,
    ConnectorUpdateRequest,
    DoorCreateRequest,
    FloorAnchorRequest,
    FloorCreateRequest,
    FloorOut,
    FloorUpdateRequest,
    SpaceCreateRequest,
    SpaceUpdateRequest,
    TaskAcceptedOut,
)
from app.schemas.object import ObjectOut
from app.services.indoor import (
    BuildingService,
    ConnectionService,
    ConnectorService,
    DoorService,
    FloorService,
    SpaceService,
)

router = APIRouter(tags=["indoor"], dependencies=[Depends(rate_limit_global)])


# ---- 9.1 / 9.2 建筑 ----


@router.post(
    "/api/v1/projects/{project_id}/buildings",
    response_model=BuildingOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_building(
    project_id: uuid.UUID,
    payload: BuildingCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BuildingOut:
    return BuildingService.create_building(db, user, project_id, payload)


@router.get("/api/v1/buildings/{building_id}", response_model=BuildingOut)
def get_building(
    building_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BuildingOut:
    return BuildingService.get_building(db, user, building_id)


# ---- 9.3 ~ 9.6 楼层与锚定 ----


@router.post(
    "/api/v1/buildings/{building_id}/floors",
    response_model=FloorOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_floor(
    building_id: uuid.UUID,
    payload: FloorCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FloorOut:
    return FloorService.create_floor(db, user, building_id, payload)


@router.patch(
    "/api/v1/floors/{floor_id}",
    response_model=FloorOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_floor(
    floor_id: uuid.UUID,
    payload: FloorUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FloorOut:
    return FloorService.update_floor(db, user, floor_id, payload)


@router.put(
    "/api/v1/floors/{floor_id}/anchor",
    response_model=TaskAcceptedOut,
    status_code=202,
    dependencies=[Depends(rate_limit_write)],
)
def set_floor_anchor(
    floor_id: uuid.UUID,
    payload: FloorAnchorRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskAcceptedOut:
    return FloorService.set_anchor(db, user, floor_id, payload, background_tasks)


@router.delete(
    "/api/v1/floors/{floor_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_floor(
    floor_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    FloorService.delete_floor(db, user, floor_id)
    return Response(status_code=204)


# ---- 10.1 / 10.2 室内空间 ----


@router.post(
    "/api/v1/floors/{floor_id}/spaces",
    response_model=ObjectOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_space(
    floor_id: uuid.UUID,
    payload: SpaceCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectOut:
    return SpaceService.create_space(db, user, floor_id, payload)


@router.patch(
    "/api/v1/spaces/{space_id}",
    response_model=ObjectOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_space(
    space_id: uuid.UUID,
    payload: SpaceUpdateRequest,
    x_lock_token: str | None = Header(None, alias="X-Lock-Token"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectOut:
    return SpaceService.update_space(
        db, user, space_id, payload, lock_token=x_lock_token
    )


# ---- 10.3 门 ----


@router.post(
    "/api/v1/floors/{floor_id}/doors",
    response_model=ObjectOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_door(
    floor_id: uuid.UUID,
    payload: DoorCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ObjectOut:
    return DoorService.create_door(db, user, floor_id, payload)


# ---- 10.4 同层连接 ----


@router.post(
    "/api/v1/floors/{floor_id}/connections",
    response_model=ConnectionOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_connection(
    floor_id: uuid.UUID,
    payload: ConnectionCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectionOut:
    return ConnectionService.create_connection(db, user, floor_id, payload)


@router.get("/api/v1/floors/{floor_id}/connections", response_model=list[ConnectionOut])
def list_connections(
    floor_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConnectionOut]:
    return ConnectionService.list_connections(db, user, floor_id)


@router.patch(
    "/api/v1/connections/{connection_id}",
    response_model=ConnectionOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_connection(
    connection_id: uuid.UUID,
    payload: ConnectionUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectionOut:
    return ConnectionService.update_connection(db, user, connection_id, payload)


@router.delete(
    "/api/v1/connections/{connection_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_connection(
    connection_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    ConnectionService.delete_connection(db, user, connection_id)
    return Response(status_code=204)


# ---- 10.5 / 10.6 跨层连接器 ----


@router.get(
    "/api/v1/buildings/{building_id}/connectors", response_model=list[ConnectorOut]
)
def list_connectors(
    building_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConnectorOut]:
    return ConnectorService.list_connectors(db, user, building_id)


@router.post(
    "/api/v1/buildings/{building_id}/connectors",
    response_model=ConnectorOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_connector(
    building_id: uuid.UUID,
    payload: ConnectorCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectorOut:
    return ConnectorService.create_connector(db, user, building_id, payload)


@router.patch(
    "/api/v1/connectors/{connector_id}",
    response_model=ConnectorOut,
    dependencies=[Depends(rate_limit_write)],
)
def update_connector(
    connector_id: uuid.UUID,
    payload: ConnectorUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConnectorOut:
    return ConnectorService.update_connector(db, user, connector_id, payload)
