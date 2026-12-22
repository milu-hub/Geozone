from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.api.system import system_router
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.exceptions import register_exception_handlers
from app.core.logging_ import RequestIDMiddleware, configure_logging
from app.core.storage import ensure_bucket
from app.services.platform_types import ensure_platform_types


def _seed_platform_types() -> None:
    """启动时幂等写入平台预置对象类型种子（失败仅告警，不阻塞启动）。"""
    db = SessionLocal()
    try:
        ensure_platform_types(db)
    except Exception as exc:  # noqa: BLE001 - 种子初始化不阻塞启动
        db.rollback()
        logging.getLogger("geozone.startup").warning(
            "平台预置对象类型初始化失败: %s", exc
        )
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # 启动时幂等确保对象存储桶存在（RustFS 初始无桶；失败仅告警，不阻塞启动）
    ensure_bucket()
    _seed_platform_types()
    if not get_settings().reviewer_usernames_set:
        logging.getLogger("geozone.startup").warning(
            "REVIEWER_USERNAMES 未配置：公共贡献审核接口将返回 403"
        )
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    # prod 关闭调试文档端点（详细设计 2.3）
    enable_docs = not settings.is_prod
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs" if enable_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if enable_docs else None,
        lifespan=lifespan,
    )

    # 中间件：请求 ID + 访问日志（RequestIDMiddleware）
    app.add_middleware(RequestIDMiddleware)

    # CORS：dev 放开；prod 按 CORS_ORIGINS 白名单（详细设计 7.3）
    if settings.is_prod:
        origins = settings.cors_origins_list
    else:
        origins = ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=bool(origins) and "*" not in origins,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "ETag", "X-Total-Count"],
    )

    register_exception_handlers(app)

    app.include_router(system_router)  # /healthz /readyz（无前缀）
    app.include_router(api_router)  # /api/v1/...

    logging.getLogger("geozone.startup").info(
        "GEOZONE API started env=%s version=%s", settings.app_env, settings.app_version
    )
    return app


app = create_app()
