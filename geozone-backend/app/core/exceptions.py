from __future__ import annotations

import logging
import traceback
from datetime import UTC, datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse


class AppError(Exception):
    """业务异常基类：code 必须同步《接口文档》附录 A 错误码总表。"""

    code: str = "INTERNAL_ERROR"
    status_code: int = 500
    message: str = "服务内部错误"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        if message:
            self.message = message
        self.details = details
        self.headers = headers or {}
        super().__init__(self.message)


# ---- 通用错误（附录 A：UNAUTHORIZED / FORBIDDEN / NOT_FOUND / VALIDATION_ERROR / INTERNAL_ERROR）----


class Unauthorized(AppError):
    code = "UNAUTHORIZED"
    status_code = 401
    message = "未认证或凭证无效"


class Forbidden(AppError):
    code = "FORBIDDEN"
    status_code = 403
    message = "无权限执行此操作"


class NotFound(AppError):
    code = "NOT_FOUND"
    status_code = 404
    message = "资源不存在"


class ValidationFailed(AppError):
    code = "VALIDATION_ERROR"
    status_code = 422
    message = "请求参数校验失败"


class InternalError(AppError):
    code = "INTERNAL_ERROR"
    status_code = 500
    message = "服务内部错误"


# ---- 认证与用户 ----


class InvalidCredentials(AppError):
    code = "INVALID_CREDENTIALS"
    status_code = 401
    message = "用户名或密码错误"


class AccountLocked(AppError):
    code = "ACCOUNT_LOCKED"
    status_code = 423
    message = "账号已锁定，请稍后再试"


class RefreshTokenInvalid(AppError):
    code = "REFRESH_TOKEN_INVALID"
    status_code = 401
    message = "刷新令牌无效"


class RefreshTokenReused(AppError):
    code = "REFRESH_TOKEN_REUSED"
    status_code = 401
    message = "刷新令牌已被使用，请重新登录"


class UsernameTaken(AppError):
    code = "USERNAME_TAKEN"
    status_code = 409
    message = "用户名已被占用"


class EmailTaken(AppError):
    code = "EMAIL_TAKEN"
    status_code = 409
    message = "邮箱已被注册"


class PasswordTooWeak(AppError):
    code = "PASSWORD_TOO_WEAK"
    status_code = 422
    message = "密码需不少于 8 位且同时包含字母和数字"


# ---- 地图数据与并发 ----


class ObjectVersionConflict(AppError):
    code = "OBJECT_VERSION_CONFLICT"
    status_code = 409
    message = "对象已被他人修改"


class LockHeldByOther(AppError):
    code = "LOCK_HELD_BY_OTHER"
    status_code = 409
    message = "对象正被他人编辑"


class GeometryInvalid(AppError):
    code = "GEOMETRY_INVALID"
    status_code = 422
    message = "几何数据不合法"


class SridMismatch(AppError):
    code = "SRID_MISMATCH"
    status_code = 422
    message = "坐标空间混用"


class AttributeValidationFailed(AppError):
    code = "ATTRIBUTE_VALIDATION_FAILED"
    status_code = 422
    message = "自定义字段校验失败"


class LevelIndexDuplicated(AppError):
    code = "LEVEL_INDEX_DUPLICATED"
    status_code = 409
    message = "楼层序号重复"


class ConnectionCrossFloor(AppError):
    code = "CONNECTION_CROSS_FLOOR"
    status_code = 422
    message = "同层连接的两端必须位于同一楼层"


class ConnectorFloorMissing(AppError):
    code = "CONNECTOR_FLOOR_MISSING"
    status_code = 422
    message = "连接器楼层与落点不一致"


# ---- 导航 ----


class RouteNotFound(AppError):
    code = "ROUTE_NOT_FOUND"
    status_code = 404
    message = "未找到可用路线"


class RouteNoAccessiblePath(AppError):
    code = "ROUTE_NO_ACCESSIBLE_PATH"
    status_code = 422
    message = "没有无障碍可达路径"


# ---- 附件与任务 ----


class MimeNotAllowed(AppError):
    code = "MIME_NOT_ALLOWED"
    status_code = 415
    message = "文件类型不支持"


class FileTooLarge(AppError):
    code = "FILE_TOO_LARGE"
    status_code = 413
    message = "文件超出大小限制"


class UploadNotFound(AppError):
    code = "UPLOAD_NOT_FOUND"
    status_code = 404
    message = "上传文件不存在"


class TaskNotFound(AppError):
    code = "TASK_NOT_FOUND"
    status_code = 404
    message = "任务不存在"


# ---- 权限与贡献 ----


class PermissionRedundant(AppError):
    code = "PERMISSION_REDUNDANT"
    status_code = 409
    message = "权限已存在"


class GranteeNotFound(AppError):
    code = "GRANTEE_NOT_FOUND"
    status_code = 404
    message = "授权对象不存在"


class ContributionStatusInvalid(AppError):
    code = "CONTRIBUTION_STATUS_INVALID"
    status_code = 409
    message = "当前状态不允许该操作"


# ---- 限流与依赖 ----


class RateLimited(AppError):
    code = "RATE_LIMITED"
    status_code = 429
    message = "请求过于频繁"

    def __init__(self, retry_after: int = 30) -> None:
        super().__init__(headers={"Retry-After": str(retry_after)})


class ResourceUnavailable(AppError):
    code = "RESOURCE_UNAVAILABLE"
    status_code = 503
    message = "依赖服务暂不可用"


# ---- 统一异常处理 ----


def error_body(
    code: str,
    message: str,
    request_id: str,
    details: Any = None,
) -> dict[str, Any]:
    return {"code": code, "message": message, "request_id": request_id, "details": details}


def register_exception_handlers(app: Any) -> None:
    from fastapi.encoders import jsonable_encoder
    from fastapi.exceptions import RequestValidationError
    from starlette.exceptions import HTTPException as StarletteHTTPException

    from app.core.logging_ import request_id_var

    logger = logging.getLogger("geozone.error")

    @app.exception_handler(AppError)
    async def _app_error(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(exc.code, exc.message, request_id_var.get("-"), exc.details),
            headers=exc.headers or None,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_body(
                "VALIDATION_ERROR",
                "请求参数校验失败",
                request_id_var.get("-"),
                {"errors": jsonable_encoder(exc.errors())},
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code_map = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
        }
        code = code_map.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(
            status_code=exc.status_code,
            content=error_body(code, str(exc.detail), request_id_var.get("-")),
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def _unhandled_error(_request: Request, exc: Exception) -> JSONResponse:
        rid = request_id_var.get("-")
        logger.error("unhandled error request_id=%s: %s\n%s", rid, exc, traceback.format_exc())
        return JSONResponse(
            status_code=500,
            content=error_body("INTERNAL_ERROR", "服务内部错误", rid),
        )


def utcnow() -> datetime:
    return datetime.now(UTC)
