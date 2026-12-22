from __future__ import annotations

from fastapi import APIRouter

from app.api.system import version_router

api_router = APIRouter()
api_router.include_router(version_router)

# 后续步骤接入：auth / users / projects(workspaces) / regions / layers /
# object-types / objects / indoor / search / navigation / favorites /
# attachments / importexport / permissions / contributions / threads
