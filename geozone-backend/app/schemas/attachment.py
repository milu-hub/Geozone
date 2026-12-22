"""附件出参入参（接口文档 14.1~14.3）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

AttachmentKindLiteral = Literal["image", "file", "floor_plan"]


class AttachmentPresignRequest(BaseModel):
    kind: AttachmentKindLiteral
    filename: str = Field(min_length=1, max_length=255)
    mime: str = Field(min_length=1, max_length=64)
    size_bytes: int = Field(ge=1)


class AttachmentPresignOut(BaseModel):
    attachment_id: uuid.UUID
    upload_url: str
    expires_in: int


class AttachmentOut(BaseModel):
    id: uuid.UUID
    kind: str
    filename: str
    mime: str
    size_bytes: int
    width: int | None = None
    height: int | None = None
    checksum: str | None = None
    created_at: datetime


class AttachmentDownloadUrlOut(BaseModel):
    download_url: str
    expires_in: int
