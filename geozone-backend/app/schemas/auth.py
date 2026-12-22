"""认证模块出参/入参（接口文档 2.x）。"""

from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_]{3,32}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str) -> str:
    """邮箱统一小写存储（详细设计 3.3.1：users.email 小写存储）。"""
    value = value.strip().lower()
    if len(value) > 255 or not EMAIL_PATTERN.match(value):
        raise ValueError("邮箱格式不正确")
    return value


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(max_length=255)
    password: str = Field(min_length=1, max_length=128)  # 强度校验在 service（PASSWORD_TOO_WEAK）
    nickname: str = Field(min_length=1, max_length=64)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        if not USERNAME_PATTERN.match(v):
            raise ValueError("用户名需为 3-32 位字母、数字或下划线")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return normalize_email(v)


class LoginRequest(BaseModel):
    username_or_email: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=8, max_length=128)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=8, max_length=128)


class UserBrief(BaseModel):
    """登录/注册/刷新响应中的用户摘要（接口文档 2.2）。"""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    nickname: str
    avatar_url: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    refresh_token: str
    user: UserBrief
