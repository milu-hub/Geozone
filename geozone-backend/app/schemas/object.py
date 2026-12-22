"""地图对象/编辑锁/离线同步 出参入参（接口文档 8.1~8.9）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import Page

VisibilityLiteral = Literal["private", "shared", "public"]
StatusLiteral = Literal["draft", "pending_review", "published", "archived"]


class ObjectCreateFields(BaseModel):
    object_type_id: uuid.UUID
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=4000)
    geometry: Any | None = None
    local_geometry: Any | None = None
    floor_id: uuid.UUID | None = None
    layer_id: uuid.UUID | None = None
    region_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list, max_length=50)
    style: dict[str, Any] = Field(default_factory=dict)
    custom_attributes: dict[str, Any] = Field(default_factory=dict)
    visibility: VisibilityLiteral = "private"
    status: StatusLiteral = "draft"
    professional: dict[str, Any] | None = None
    attributes_bypass: bool = False


class ObjectCreateRequest(ObjectCreateFields):
    pass


class SyncCreatePayload(ObjectCreateFields):
    project_id: uuid.UUID


class ObjectUpdateFields(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=4000)
    geometry: Any | None = None
    local_geometry: Any | None = None
    floor_id: uuid.UUID | None = None
    layer_id: uuid.UUID | None = None
    region_id: uuid.UUID | None = None
    parent_id: uuid.UUID | None = None
    tags: list[str] | None = Field(default=None, max_length=50)
    style: dict[str, Any] | None = None
    custom_attributes: dict[str, Any] | None = None
    visibility: VisibilityLiteral | None = None
    status: StatusLiteral | None = None
    professional: dict[str, Any] | None = None
    attributes_bypass: bool = False


class ObjectUpdateRequest(ObjectUpdateFields):
    expected_version: int = Field(ge=1)


class ObjectOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    object_type_id: uuid.UUID
    layer_id: uuid.UUID | None
    region_id: uuid.UUID | None
    parent_id: uuid.UUID | None
    name: str
    description: str
    geometry: dict[str, Any] | None = None
    local_geometry: dict[str, Any] | None = None
    floor_id: uuid.UUID | None = None
    tags: list[str]
    style: dict[str, Any]
    custom_attributes: dict[str, Any]
    visibility: str
    status: str
    version: int
    owner_id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    professional: dict[str, Any] | None = None


class ObjectChunkOut(Page[ObjectOut]):
    next_since: datetime | None = None


class ObjectHistoryItem(BaseModel):
    version: int | None
    user_id: uuid.UUID
    action: str
    summary: dict[str, Any] | None
    created_at: datetime


# ---- 编辑锁（8.8）----


class LockOut(BaseModel):
    lock_token: str
    expires_in: int


class LockRefreshOut(BaseModel):
    expires_in: int


class LockTokenRequest(BaseModel):
    lock_token: str = Field(min_length=1, max_length=128)


# ---- 离线同步（8.9）----


class SyncOperation(BaseModel):
    client_op_id: str = Field(min_length=1, max_length=64)
    action: Literal["create", "update", "delete"]
    object_id: uuid.UUID | None = None
    base_version: int | None = Field(default=None, ge=1)
    payload: dict[str, Any] | None = None


class SyncBatchRequest(BaseModel):
    operations: list[SyncOperation] = Field(max_length=500)


class SyncResult(BaseModel):
    client_op_id: str
    status: Literal["applied", "conflict", "duplicate", "failed"]
    new_version: int | None = None
    object_id: uuid.UUID | None = None
    server_object: ObjectOut | None = None
    error: dict[str, str] | None = None


class SyncBatchResponse(BaseModel):
    results: list[SyncResult]
