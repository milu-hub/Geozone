"""数据导入导出出参入参（接口文档 15.1~15.2）。"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

ExportFormatLiteral = Literal["geojson", "gpx"]
ExportIncludeLiteral = Literal["objects", "floors", "connectors"]


class ExportCreateRequest(BaseModel):
    format: ExportFormatLiteral = "geojson"
    include: list[ExportIncludeLiteral] = Field(default_factory=list, max_length=3)
    region_id: uuid.UUID | None = None


class ImportCreateRequest(BaseModel):
    format: Literal["geojson"] = "geojson"
    attachment_id: uuid.UUID
