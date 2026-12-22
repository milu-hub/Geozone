"""模板路由（接口文档 7.5~7.7）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.user import User
from app.schemas.template import TemplateCreateRequest, TemplateOut
from app.services.template import TemplateService

router = APIRouter(
    prefix="/api/v1/templates",
    tags=["templates"],
    dependencies=[Depends(rate_limit_global)],
)


@router.get("", response_model=list[TemplateOut])
def list_templates(
    workspace_id: uuid.UUID | None = Query(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TemplateOut]:
    return TemplateService.list_templates(db, user, workspace_id)


@router.post(
    "",
    response_model=TemplateOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def create_template(
    payload: TemplateCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TemplateOut:
    return TemplateService.create_template(db, user, payload)


@router.delete(
    "/{template_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def delete_template(
    template_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    TemplateService.delete_template(db, user, template_id)
    return Response(status_code=204)
