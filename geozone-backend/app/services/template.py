"""模板应用：创建项目时把 map_templates.payload 复制进新项目（接口 4.2、详细设计 3.3.2）。

payload 结构（与 7.6 保存模板时提取的结构一致）：
{
  "object_types": [
    { "code", "name", "icon"?, "geometry_kind", "is_system"?,
      "attributes": [ { "key", "label", "field_type", "required"?, "default_value"?,
                        "options"?, "searchable"?, "schema_version"? } ] }
  ],
  "layers": [
    { "name", "order_index"?, "default_visible"?, "style"? }
  ]
}
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.exceptions import ValidationFailed
from app.models.enums import FieldType, GeometryKind
from app.models.map import AttributeDefinition, MapLayer, MapProject, ObjectType

_GEOMETRY_KINDS = {m.value for m in GeometryKind}
_FIELD_TYPES = {m.value for m in FieldType}


def _as_dict(value: object) -> dict | None:
    return value if isinstance(value, dict) else None


def apply_template(db: Session, project: MapProject, payload: object) -> None:
    """将模板内容复制进项目（在调用方事务内执行，不提交）。"""
    data = _as_dict(payload)
    if data is None:
        raise ValidationFailed("模板内容不合法")

    object_types = data.get("object_types") or []
    layers = data.get("layers") or []
    if not isinstance(object_types, list) or not isinstance(layers, list):
        raise ValidationFailed("模板内容不合法")

    seen_codes: set[str] = set()
    for raw_type in object_types:
        item = _as_dict(raw_type)
        if item is None:
            raise ValidationFailed("模板对象类型不合法")
        code = str(item.get("code") or "").strip()
        name = str(item.get("name") or "").strip()
        geometry_kind = str(item.get("geometry_kind") or "")
        if not code or not name or geometry_kind not in _GEOMETRY_KINDS:
            raise ValidationFailed("模板对象类型不合法")
        if code in seen_codes:
            raise ValidationFailed(f"模板包含重复的对象类型: {code}")
        seen_codes.add(code)

        object_type = ObjectType(
            project_id=project.id,
            code=code[:32],
            name=name[:64],
            icon=item.get("icon"),
            geometry_kind=geometry_kind,
            is_system=bool(item.get("is_system", False)),
        )
        db.add(object_type)
        db.flush()

        raw_attrs = item.get("attributes") or []
        if not isinstance(raw_attrs, list):
            raise ValidationFailed("模板字段定义不合法")
        seen_keys: set[str] = set()
        for raw_attr in raw_attrs:
            attr = _as_dict(raw_attr)
            if attr is None:
                raise ValidationFailed("模板字段定义不合法")
            key = str(attr.get("key") or "").strip()
            label = str(attr.get("label") or "").strip()
            field_type = str(attr.get("field_type") or "")
            if not key or not label or field_type not in _FIELD_TYPES or key in seen_keys:
                raise ValidationFailed("模板字段定义不合法")
            seen_keys.add(key)
            db.add(
                AttributeDefinition(
                    object_type_id=object_type.id,
                    key=key[:32],
                    label=label[:64],
                    field_type=field_type,
                    required=bool(attr.get("required", False)),
                    default_value=attr.get("default_value"),
                    options=attr.get("options"),
                    searchable=bool(attr.get("searchable", False)),
                    schema_version=int(attr.get("schema_version", 1)),
                )
            )

    for raw_layer in layers:
        layer = _as_dict(raw_layer)
        if layer is None:
            raise ValidationFailed("模板图层不合法")
        layer_name = str(layer.get("name") or "").strip()
        if not layer_name:
            raise ValidationFailed("模板图层不合法")
        db.add(
            MapLayer(
                project_id=project.id,
                name=layer_name[:64],
                order_index=int(layer.get("order_index", 0)),
                default_visible=bool(layer.get("default_visible", True)),
                style=dict(_as_dict(layer.get("style")) or {}),
            )
        )
