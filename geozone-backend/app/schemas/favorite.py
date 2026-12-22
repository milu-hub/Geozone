"""收藏出参入参（接口文档 13）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

TargetTypeLiteral = Literal["object", "route", "region"]


class FavoriteCreateRequest(BaseModel):
    target_type: TargetTypeLiteral
    target_id: uuid.UUID


class FavoriteOut(BaseModel):
    target_type: str
    target_id: uuid.UUID
    created_at: datetime
    summary: dict[str, Any] | None = None
