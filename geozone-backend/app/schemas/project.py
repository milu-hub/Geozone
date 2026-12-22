"""地图项目出参/入参（接口文档 4.1~4.8）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ProjectOut(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    description: str
    status: str
    role: str
    object_count: int
    created_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class ProjectStats(BaseModel):
    regions: int
    objects: int
    floors: int


class ProjectDetailOut(ProjectOut):
    stats: ProjectStats


class ProjectCreateRequest(BaseModel):
    workspace_id: uuid.UUID
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    template_id: uuid.UUID | None = None


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    status: Literal["active", "archived"] | None = None


class ProjectVersionCreateRequest(BaseModel):
    description: str = Field(min_length=1, max_length=255)


class ProjectVersionOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    version_no: int
    source: str
    description: str | None
    created_by: uuid.UUID | None
    created_at: datetime


class RestoreConflict(BaseModel):
    object_id: str
    reason: str
    target_version: int | None = None
    current_version: int | None = None


class RestoreResult(BaseModel):
    restored_objects: int
    conflicts: list[RestoreConflict]
