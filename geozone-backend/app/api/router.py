from __future__ import annotations

from fastapi import APIRouter

from app.api.attachments import router as attachments_router
from app.api.auth import router as auth_router
from app.api.contributions import router as contributions_router
from app.api.favorites import router as favorites_router
from app.api.importexport import router as importexport_router
from app.api.indoor import router as indoor_router
from app.api.layers import router as layers_router
from app.api.navigation import router as navigation_router
from app.api.object_locks import router as object_locks_router
from app.api.object_types import router as object_types_router
from app.api.objects import router as objects_router
from app.api.permissions import router as permissions_router
from app.api.projects import router as projects_router
from app.api.regions import router as regions_router
from app.api.search import router as search_router
from app.api.sync import router as sync_router
from app.api.system import version_router
from app.api.templates import router as templates_router
from app.api.users import router as users_router
from app.api.workspaces import router as workspaces_router

api_router = APIRouter()
api_router.include_router(version_router)
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(workspaces_router)
api_router.include_router(projects_router)
api_router.include_router(regions_router)
api_router.include_router(layers_router)
api_router.include_router(object_types_router)
api_router.include_router(templates_router)
api_router.include_router(objects_router)
api_router.include_router(object_locks_router)
api_router.include_router(sync_router)
api_router.include_router(indoor_router)
api_router.include_router(search_router)
api_router.include_router(navigation_router)
api_router.include_router(favorites_router)
api_router.include_router(attachments_router)
api_router.include_router(importexport_router)
api_router.include_router(permissions_router)
api_router.include_router(contributions_router)
