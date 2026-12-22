"""分享与权限 ACL 出参入参（接口文档 16.1~16.3）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, model_validator

GranteeTypeLiteral = Literal["user", "workspace", "public"]
PermissionLevelLiteral = Literal["view", "edit", "manage"]


class PermissionCreateRequest(BaseModel):
    grantee_type: GranteeTypeLiteral
    grantee_id: uuid.UUID | None = None
    level: PermissionLevelLiteral

    @model_validator(mode="after")
    def _check_grantee(self) -> PermissionCreateRequest:
        if self.grantee_type == "public":
            if self.grantee_id is not None:
                raise ValueError("public 授权不能指定 grantee_id")
        elif self.grantee_id is None:
            raise ValueError("user/workspace 授权必须指定 grantee_id")
        return self


class PermissionOut(BaseModel):
    id: uuid.UUID
    resource_type: str
    resource_id: uuid.UUID
    grantee_type: str
    grantee_id: uuid.UUID | None = None
    grantee_name: str | None = None
    level: str
    created_by: uuid.UUID | None = None
    created_at: datetime
