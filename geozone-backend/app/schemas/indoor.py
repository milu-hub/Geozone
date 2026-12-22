"""室内模块出参入参（接口文档 9.1~9.6、10.1~10.6）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.object import ObjectOut

VisibilityLiteral = Literal["private", "shared", "public"]
OpeningStatusLiteral = Literal["unknown", "open", "restricted", "closed"]
ConnectorTypeLiteral = Literal["stairs", "elevator", "escalator", "ramp"]
ConnectionTypeLiteral = Literal["walkable", "passage"]
VerificationLiteral = Literal["unverified", "field_verified", "platform_verified"]


class BaseMapPlacement(BaseModel):
    """楼层参考底图在本地平面中的校准摆放（中心/尺寸，米；旋转角，度，逆时针为正）。"""

    model_config = ConfigDict(extra="forbid")

    center_x_m: float = Field(ge=-1_000_000, le=1_000_000, allow_inf_nan=False)
    center_y_m: float = Field(ge=-1_000_000, le=1_000_000, allow_inf_nan=False)
    width_m: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    height_m: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    rotation_deg: float = Field(default=0.0, ge=-360, le=360, allow_inf_nan=False)


class PlaneSize(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width_m: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    height_m: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    base_map: BaseMapPlacement | None = None


class BuildingCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    building_type: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=255)
    geometry: Any | None = None
    description: str | None = Field(default=None, max_length=4000)
    visibility: VisibilityLiteral = "private"


class FloorOut(BaseModel):
    id: uuid.UUID
    building_id: uuid.UUID
    name: str
    level_index: int
    plane_size: dict[str, Any] | None = None
    height_m: float | None = None
    anchor: dict[str, Any]
    base_attachment_id: uuid.UUID | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class BuildingOut(ObjectOut):
    building_id: uuid.UUID
    floors: list[FloorOut] = Field(default_factory=list)


class FloorCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=32)
    level_index: int = Field(ge=-100, le=1000)
    plane_size: PlaneSize | None = None
    height_m: float | None = Field(default=None, gt=0, le=9999.99, allow_inf_nan=False)
    anchor: Any | None = None


class FloorUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    level_index: int | None = Field(default=None, ge=-100, le=1000)
    plane_size: PlaneSize | None = None
    height_m: float | None = Field(default=None, gt=0, le=9999.99, allow_inf_nan=False)
    base_attachment_id: uuid.UUID | None = None
    expected_version: int = Field(ge=1)


class FloorAnchorRequest(BaseModel):
    control_points: list[dict[str, Any]] | None = None
    affine: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> FloorAnchorRequest:
        if (self.control_points is None) == (self.affine is None):
            raise ValueError("control_points 与 affine 必须二选一")
        return self


class TaskAcceptedOut(BaseModel):
    task_id: str


class SpaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    space_type: str = Field(min_length=1, max_length=16)
    local_geometry: Any


class SpaceUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    space_type: str | None = Field(default=None, min_length=1, max_length=16)
    local_geometry: Any | None = None
    expected_version: int = Field(ge=1)


class DoorCreateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    local_geometry: Any
    space_a_id: uuid.UUID | None = None
    space_b_id: uuid.UUID | None = None
    is_entrance: bool = False
    opening_status: OpeningStatusLiteral = "unknown"


class ConnectionCreateRequest(BaseModel):
    space_a_id: uuid.UUID
    space_b_id: uuid.UUID
    connection_type: ConnectionTypeLiteral = "walkable"
    is_open: bool = True


class ConnectionUpdateRequest(BaseModel):
    is_open: bool | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> ConnectionUpdateRequest:
        if self.is_open is None:
            raise ValueError("至少提供 is_open")
        return self


class ConnectionOut(BaseModel):
    id: uuid.UUID
    floor_id: uuid.UUID
    space_a_id: uuid.UUID
    space_b_id: uuid.UUID
    connection_type: str
    is_open: bool


class ConnectorPosition(BaseModel):
    level_index: int
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)


class ConnectorCreateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    connector_type: ConnectorTypeLiteral
    floor_ids: list[int] = Field(min_length=1, max_length=200)
    positions: list[ConnectorPosition] = Field(min_length=1, max_length=200)
    bidirectional: bool = True
    is_open: bool = True
    accessible: bool = False
    access_restriction: str | None = Field(default=None, max_length=64)
    verified_status: VerificationLiteral = "unverified"


class ConnectorUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    connector_type: ConnectorTypeLiteral | None = None
    floor_ids: list[int] | None = Field(default=None, min_length=1, max_length=200)
    positions: list[ConnectorPosition] | None = Field(default=None, min_length=1, max_length=200)
    bidirectional: bool | None = None
    is_open: bool | None = None
    accessible: bool | None = None
    access_restriction: str | None = Field(default=None, max_length=64)
    verified_status: VerificationLiteral | None = None
    expected_version: int = Field(ge=1)


class ConnectorOut(BaseModel):
    id: uuid.UUID
    building_id: uuid.UUID
    name: str
    connector_type: str
    floor_ids: list[int]
    positions: list[dict[str, Any]]
    from_pos: dict[str, Any] | None = None
    to_pos: dict[str, Any] | None = None
    bidirectional: bool
    is_open: bool
    accessible: bool
    access_restriction: str | None = None
    verified_status: str
    version: int
