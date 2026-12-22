from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import time
import uuid
from datetime import UTC, datetime

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_SENSITIVE_PATTERN = re.compile(
    r"(password|passwd|token|secret|authorization|email)\s*[=:]\s*\S+",
    re.IGNORECASE,
)


def mask_sensitive(text: str) -> str:
    """日志脱敏：password/token/secret/authorization/email 等键值一律打码（详细设计 7.4）。"""
    return _SENSITIVE_PATTERN.sub(lambda m: f"{m.group(1)}=***", text)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_var.get("-"),
            "msg": mask_sensitive(record.getMessage()),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())
    # 幂等：避免重复添加 handler（uvicorn reload / 测试多次创建 app）
    for h in list(root.handlers):
        if getattr(h, "_geozone_json", False):
            root.removeHandler(h)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler._geozone_json = True  # type: ignore[attr-defined]
    root.addHandler(handler)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """为每个请求生成/透传 X-Request-ID，并输出访问日志。"""

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        token = request_id_var.set(rid)
        started = time.perf_counter()
        logger = logging.getLogger("geozone.access")
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "unhandled exception",
                extra={"extra_fields": {"method": request.method, "path": request.url.path}},
            )
            raise
        finally:
            request_id_var.reset(token)

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        # 在 reset 之后写访问日志仍要带上 request_id，因此临时再 set 一次
        token2 = request_id_var.set(rid)
        try:
            response.headers["X-Request-ID"] = rid
            logger.info(
                "%s %s -> %s (%.2fms)",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
                extra={"extra_fields": {"method": request.method, "path": request.url.path,
                                        "status": response.status_code, "duration_ms": duration_ms}},
            )
        finally:
            request_id_var.reset(token2)
        return response
