"""公共贡献与审核出参入参（接口文档 17.1~17.5）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ContributionTypeLiteral = Literal["add", "modify", "fix"]
ReviewDecisionLiteral = Literal["approve", "reject"]


class ContributionCreateRequest(BaseModel):
    contribution_type: ContributionTypeLiteral
    payload: dict[str, Any]
    target_object_id: uuid.UUID | None = None


class ContributionReviewRequest(BaseModel):
    decision: ReviewDecisionLiteral
    comment: str | None = Field(default=None, max_length=255)


class ContributionOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    contribution_type: str
    payload: dict[str, Any]
    target_object_id: uuid.UUID | None = None
    status: str
    reject_reason: str | None = None
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    reviewed_by: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime
    published_object_id: uuid.UUID | None = None
