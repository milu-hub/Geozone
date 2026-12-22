"""用户模块路由（接口文档 3.1~3.3）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import (
    Principal,
    get_current_principal,
    get_current_user,
    rate_limit_global,
    rate_limit_write,
)
from app.models.user import User
from app.schemas.user import DeleteAccountRequest, UserMe, UserUpdateRequest
from app.services.user import UserService

router = APIRouter(
    prefix="/api/v1/users",
    tags=["users"],
    dependencies=[Depends(rate_limit_global)],
)


@router.get("/me", response_model=UserMe)
def get_me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMe:
    return UserService.get_me(db, user)


@router.patch("/me", response_model=UserMe, dependencies=[Depends(rate_limit_write)])
def update_me(
    payload: UserUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMe:
    return UserService.update_me(db, user, payload)


@router.delete("/me", status_code=204, dependencies=[Depends(rate_limit_write)])
def delete_me(
    payload: DeleteAccountRequest,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
) -> Response:
    UserService.delete_me(db, principal, payload)
    return Response(status_code=204)
