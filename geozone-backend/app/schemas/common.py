"""通用响应结构（接口文档 1.4 分页信封）。"""

from __future__ import annotations

from pydantic import BaseModel


class Page[T](BaseModel):
    items: list[T]
    page: int
    page_size: int
    total: int
