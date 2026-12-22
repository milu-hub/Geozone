"""专业属性字段模型（road / building / space / door，接口 8.x professional 子对象）。"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field


class RoadProfessionalFields(BaseModel):
    road_class: str | None = Field(default=None, min_length=1, max_length=16)
    surface: str | None = Field(default=None, max_length=16)
    width_m: float | None = None
    slope_pct: float | None = None
    access_mode: str | None = Field(default=None, max_length=16)
    vehicle_limit: str | None = Field(default=None, max_length=64)
    height_limit_m: float | None = None
    weight_limit_t: float | None = None
    direction: Literal["two_way", "one_way_forward", "one_way_backward"] | None = None
    node_refs: Any | None = None
    data_source: str | None = Field(default=None, max_length=32)
    verified_status: Literal["unverified", "field_verified", "platform_verified"] | None = None


class BuildingProfessionalFields(BaseModel):
    building_type: str | None = Field(default=None, max_length=32)
    address: str | None = Field(default=None, max_length=255)


class SpaceProfessionalFields(BaseModel):
    space_type: str | None = Field(default=None, max_length=16)
    area_m2: float | None = None


class DoorProfessionalFields(BaseModel):
    space_a_id: uuid.UUID | None = None
    space_b_id: uuid.UUID | None = None
    is_entrance: bool | None = None
    opening_status: Literal["unknown", "open", "restricted", "closed"] | None = None
