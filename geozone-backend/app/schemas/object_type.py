"""对象类型与字段定义出参/入参（接口文档 7.1~7.4）。"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field

GeometryKindLiteral = Literal["point", "line", "polygon", "any"]
FieldTypeLiteral = Literal[
    "text",
    "number",
    "datetime",
    "enum_single",
    "enum_multi",
    "bool",
    "image",
    "file",
    "phone",
    "relation",
    "longtext",
]


class AttributeOut(BaseModel):
    id: uuid.UUID
    key: str
    label: str
    field_type: str
    required: bool
    searchable: bool
    schema_version: int
    options: Any | None
    default_value: Any | None


class ObjectTypeOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    code: str
    name: str
    icon: str | None
    geometry_kind: str
    is_system: bool
    attributes: list[AttributeOut]


class AttributeCreate(BaseModel):
    key: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=64)
    field_type: FieldTypeLiteral
    required: bool = False
    searchable: bool = False
    options: Any | None = None
    default_value: Any | None = None


class ObjectTypeCreateRequest(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=64)
    icon: str | None = Field(default=None, max_length=64)
    geometry_kind: GeometryKindLiteral
    attributes: list[AttributeCreate] = Field(default_factory=list)


class AttributePatch(BaseModel):
    """带 id=修改已有字段；不带 id=追加新字段（追加时 key/label/field_type 必填）。"""

    id: uuid.UUID | None = None
    key: str | None = Field(default=None, min_length=1, max_length=32)
    label: str | None = Field(default=None, min_length=1, max_length=64)
    field_type: FieldTypeLiteral | None = None
    required: bool | None = None
    searchable: bool | None = None
    options: Any | None = None
    default_value: Any | None = None


class ObjectTypeUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    icon: str | None = Field(default=None, max_length=64)
    geometry_kind: GeometryKindLiteral | None = None
    attributes: list[AttributePatch] | None = None
    bump_schema_version: bool = False
