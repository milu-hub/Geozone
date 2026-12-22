"""导航与路线出参入参（接口文档 12.1~12.4）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, model_validator


class PlanEndpoint(BaseModel):
    """规划端点：object（对象）/ coord（WGS84）/ floor（楼层本地坐标）。"""

    kind: Literal["object", "coord", "floor"] | None = None
    object_id: uuid.UUID | None = None
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    floor_id: uuid.UUID | None = None
    x: float | None = Field(default=None, allow_inf_nan=False)
    y: float | None = Field(default=None, allow_inf_nan=False)

    @model_validator(mode="after")
    def _check(self) -> PlanEndpoint:
        if self.kind is None:
            if self.object_id is not None:
                self.kind = "object"
            elif self.floor_id is not None:
                self.kind = "floor"
            elif self.lat is not None and self.lng is not None:
                self.kind = "coord"
            else:
                raise ValueError("端点需指定 kind（object/coord/floor）及对应字段")
        if self.kind == "object":
            if self.object_id is None:
                raise ValueError("kind=object 需要 object_id")
        elif self.kind == "coord":
            if self.lat is None or self.lng is None:
                raise ValueError("kind=coord 需要 lat 与 lng")
        else:
            if self.floor_id is None or self.x is None or self.y is None:
                raise ValueError("楼层坐标端点需要 floor_id、x、y")
        return self


class OutdoorStep(BaseModel):
    kind: Literal["outdoor"] = "outdoor"
    geometry: dict[str, Any]


class ConnectorStep(BaseModel):
    kind: Literal["connector"] = "connector"
    connector_type: str
    from_level: int
    to_level: int


class IndoorStep(BaseModel):
    kind: Literal["indoor"] = "indoor"
    floor_id: uuid.UUID
    local_geometry: dict[str, Any]


RouteStep = Annotated[OutdoorStep | ConnectorStep | IndoorStep, Field(discriminator="kind")]


class NavigationPlanRequest(BaseModel):
    origin: PlanEndpoint
    destination: PlanEndpoint
    travel_mode: Literal["foot", "vehicle"] = "foot"
    accessible_only: bool = False


class NavigationPlanResponse(BaseModel):
    distance_m: float
    steps: list[RouteStep]
    warnings: list[str] = Field(default_factory=list)


class RoutePoint(BaseModel):
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)
    floor_id: uuid.UUID | None = None


class RouteCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    travel_mode: Literal["foot", "vehicle"] = "foot"
    points: list[RoutePoint] = Field(min_length=2, max_length=5000)


class RouteUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    travel_mode: Literal["foot", "vehicle"] | None = None
    points: list[RoutePoint] | None = Field(default=None, min_length=2, max_length=5000)


class RouteOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    travel_mode: str
    points: list[dict[str, Any]]
    is_navigable: bool
    created_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class NavigationHistoryItem(BaseModel):
    id: uuid.UUID
    request: dict[str, Any]
    result_summary: dict[str, Any] | None = None
    created_at: datetime
