"""工作空间与成员模块出参/入参（接口文档 4.9~4.12）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class WorkspaceOut(BaseModel):
    """GET /workspaces 列表项（接口文档 4.9）。"""

    id: uuid.UUID
    name: str
    type: str
    role: str
    member_count: int
    created_at: datetime


class WorkspaceCreateRequest(BaseModel):
    """POST /workspaces 请求（接口文档 4.10）。"""

    name: str = Field(min_length=1, max_length=64)


class MemberOut(BaseModel):
    """GET /workspaces/{id}/members 列表项（接口文档 4.11）。"""

    user_id: uuid.UUID
    username: str
    nickname: str
    role: str
    created_at: datetime


class MemberCreateRequest(BaseModel):
    """POST /workspaces/{id}/members 请求（接口文档 4.11）。owner 角色仅创建者持有，不可指派。"""

    username_or_email: str = Field(min_length=1, max_length=255)
    role: Literal["editor", "viewer"]


class MemberUpdateRequest(BaseModel):
    """PATCH /workspaces/{id}/members/{user_id} 请求（接口文档 4.12）。"""

    role: Literal["editor", "viewer"]
