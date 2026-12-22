"""图层模块出参/入参（接口文档 6.1~6.5）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class LayerCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    default_visible: bool = True
    style: dict[str, Any] = Field(default_factory=dict)


class LayerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    default_visible: bool | None = None
    style: dict[str, Any] | None = None
    expected_version: int = Field(ge=1)


class LayerOrderRequest(BaseModel):
    order_index: int = Field(ge=0)
    expected_version: int = Field(ge=1)


class LayerOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    order_index: int
    default_visible: bool
    style: dict[str, Any]
    version: int
    created_at: datetime
    updated_at: datetime
