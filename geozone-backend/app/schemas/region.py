"""区域模块出参/入参（接口文档 5.1~5.4）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RegionCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    parent_id: uuid.UUID | None = None
    geometry: Any  # GeoJSON Polygon / MultiPolygon（服务端校验并归一为 MultiPolygon）


class RegionUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    geometry: Any | None = None
    expected_version: int = Field(ge=1)


class RegionOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    geometry: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime
