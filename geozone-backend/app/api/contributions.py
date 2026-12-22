"""公共贡献与审核路由（接口文档 17.1~17.5）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.enums import ContributionStatus
from app.models.user import User
from app.schemas.common import Page
from app.schemas.contribution import (
    ContributionCreateRequest,
    ContributionOut,
    ContributionReviewRequest,
)
from app.services.contribution import ContributionService

router = APIRouter(tags=["contributions"], dependencies=[Depends(rate_limit_global)])


@router.post(
    "/api/v1/contributions",
    response_model=ContributionOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_contribution(
    payload: ContributionCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContributionOut:
    return ContributionService.create(db, user, payload)


@router.get("/api/v1/contributions", response_model=Page[ContributionOut])
def list_contributions(
    status: ContributionStatus | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[ContributionOut]:
    return ContributionService.list_contributions(
        db,
        user,
        status=status.value if status is not None else None,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/api/v1/contributions/{contribution_id}/submit",
    response_model=ContributionOut,
    dependencies=[Depends(rate_limit_write)],
)
def submit_contribution(
    contribution_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContributionOut:
    return ContributionService.submit(db, user, contribution_id)


@router.post(
    "/api/v1/contributions/{contribution_id}/withdraw",
    response_model=ContributionOut,
    dependencies=[Depends(rate_limit_write)],
)
def withdraw_contribution(
    contribution_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContributionOut:
    return ContributionService.withdraw(db, user, contribution_id)


@router.post(
    "/api/v1/contributions/{contribution_id}/review",
    response_model=ContributionOut,
    dependencies=[Depends(rate_limit_write)],
)
def review_contribution(
    contribution_id: uuid.UUID,
    payload: ContributionReviewRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContributionOut:
    return ContributionService.review(db, user, contribution_id, payload)
