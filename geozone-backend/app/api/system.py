from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.redis import get_redis_client

system_router = APIRouter(tags=["system"])
version_router = APIRouter(prefix="/api/v1", tags=["system"])


@system_router.get("/healthz")
def healthz() -> dict[str, str]:
    """存活探针：仅表示进程可响应，不检查依赖（详细设计 8.2）。"""
    return {"status": "ok"}


def _check_storage() -> bool:
    from app.core.storage import get_storage_client

    settings = get_settings()
    try:
        get_storage_client().bucket_exists(settings.s3_bucket)
        return True
    except Exception:
        return False


@system_router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> JSONResponse:
    """就绪探针：检查 db / redis / storage 依赖，任一失败返回 503（部署摘流依据）。"""
    checks: dict[str, str] = {}

    try:
        db.execute(text("SELECT 1"))
        checks["db"] = "ok"
    except Exception:
        checks["db"] = "error"

    try:
        get_redis_client().ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "error"

    checks["storage"] = "ok" if _check_storage() else "error"

    ok = all(v == "ok" for v in checks.values())
    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ok" if ok else "degraded", "checks": checks},
    )


@version_router.get("/version")
def version() -> dict[str, str]:
    settings = get_settings()
    return {
        "version": settings.app_version,
        "commit": settings.git_commit,
        "env": settings.app_env,
    }
