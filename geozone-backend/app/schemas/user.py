"""用户模块出参/入参（接口文档 3.x）。"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserMe(BaseModel):
    """GET /users/me 响应（接口文档 3.1）。"""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: str
    nickname: str
    avatar_url: str | None = None
    created_at: datetime


class UserUpdateRequest(BaseModel):
    """PATCH /users/me 请求（接口文档 3.2，字段均可选）。"""

    nickname: str | None = Field(default=None, min_length=1, max_length=64)
    avatar_attachment_id: uuid.UUID | None = None


class DeleteAccountRequest(BaseModel):
    """DELETE /users/me 请求（接口文档 3.3）。"""

    password: str = Field(min_length=1, max_length=128)
    confirm_text: str = Field(min_length=1, max_length=16)

    @field_validator("confirm_text")
    @classmethod
    def _confirm(cls, v: str) -> str:
        if v != "DELETE":
            raise ValueError('confirm_text 必须为 "DELETE"')
        return v
