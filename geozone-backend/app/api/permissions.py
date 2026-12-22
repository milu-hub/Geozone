"""分享与权限 ACL 路由（接口文档 16.1~16.3）。"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, rate_limit_global, rate_limit_write
from app.models.enums import ResourceType
from app.models.user import User
from app.schemas.permission import PermissionCreateRequest, PermissionOut
from app.services.sharing import SharingService

router = APIRouter(tags=["permissions"], dependencies=[Depends(rate_limit_global)])


@router.get(
    "/api/v1/resources/{resource_type}/{resource_id}/permissions",
    response_model=list[PermissionOut],
)
def list_permissions(
    resource_type: ResourceType,
    resource_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PermissionOut]:
    return SharingService.list_permissions(db, user, resource_type.value, resource_id)


@router.post(
    "/api/v1/resources/{resource_type}/{resource_id}/permissions",
    response_model=PermissionOut,
    status_code=201,
    dependencies=[Depends(rate_limit_write)],
)
def grant_permission(
    resource_type: ResourceType,
    resource_id: uuid.UUID,
    payload: PermissionCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PermissionOut:
    return SharingService.grant_permission(
        db, user, resource_type.value, resource_id, payload
    )


@router.delete(
    "/api/v1/permissions/{permission_id}",
    status_code=204,
    dependencies=[Depends(rate_limit_write)],
)
def revoke_permission(
    permission_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    SharingService.revoke_permission(db, user, permission_id)
    return Response(status_code=204)
