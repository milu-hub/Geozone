"""模板出参/入参（接口文档 7.5~7.7）。"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class TemplateOut(BaseModel):
    id: uuid.UUID
    name: str
    workspace_id: uuid.UUID | None
    source_project_id: uuid.UUID | None
    created_at: datetime


class TemplateCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    workspace_id: uuid.UUID
    source_project_id: uuid.UUID
