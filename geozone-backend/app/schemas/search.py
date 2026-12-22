"""搜索出参（接口文档 11.1）。"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel

from app.schemas.common import Page


class SearchContext(BaseModel):
    project: str | None = None
    region: str | None = None
    building: str | None = None
    floor: str | None = None


class SearchItem(BaseModel):
    id: uuid.UUID
    name: str
    object_type: str
    context: SearchContext
    geometry: dict[str, Any] | None = None
    score: float


class SearchResponse(Page[SearchItem]):
    pass
