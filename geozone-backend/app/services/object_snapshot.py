"""对象全量快照（object_versions.data）序列化 / 应用（详细设计 3.3.4）。

快照格式（与 MapObject 通用字段一一对应）：
{
  "name", "description", "object_type_id", "layer_id", "region_id", "parent_id",
  "floor_id", "tags", "style", "custom_attributes", "visibility", "status",
  "geom": <GeoJSON Geometry dict>, "local_geom": <GeoJSON dict | null>
}
专业属性（roads/buildings/spaces/doors）在对象模块接入时以 "professional" 子对象扩展。
"""

from __future__ import annotations

import json
import uuid
from typing import cast

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from shapely.geometry import mapping, shape

from app.models.map import MapObject

_REQUIRED_KEYS = ("name", "object_type_id", "geom")


def _geom_to_geojson(value: object | None) -> dict | None:
    if value is None:
        return None
    geom = to_shape(cast("WKBElement | WKTElement", value))
    if geom.is_empty:
        return None
    # mapping() 含 tuple 坐标，经 JSON 往返归一为 list，保证 JSONB 存储稳定
    return json.loads(json.dumps(mapping(geom)))


def build_snapshot(obj: MapObject) -> dict:
    """把 MapObject 当前状态转为可入库的 JSONB 全量快照。"""
    return {
        "name": obj.name,
        "description": obj.description,
        "object_type_id": str(obj.object_type_id),
        "layer_id": str(obj.layer_id) if obj.layer_id else None,
        "region_id": str(obj.region_id) if obj.region_id else None,
        "parent_id": str(obj.parent_id) if obj.parent_id else None,
        "floor_id": str(obj.floor_id) if obj.floor_id else None,
        "tags": list(obj.tags) if obj.tags else [],
        "style": dict(obj.style or {}),
        "custom_attributes": dict(obj.custom_attributes or {}),
        "visibility": obj.visibility,
        "status": obj.status,
        "geom": _geom_to_geojson(obj.geom),
        "local_geom": _geom_to_geojson(obj.local_geom),
    }


def apply_snapshot(obj: MapObject, data: object) -> None:
    """把快照写回 MapObject（不修改 version/owner，不提交事务）；数据非法抛 ValueError。

    先完整解析校验、再统一赋值，避免半途失败留下部分字段被改写的脏对象。
    """
    if not isinstance(data, dict):
        raise ValueError("快照格式错误")
    for key in _REQUIRED_KEYS:
        if data.get(key) is None:
            raise ValueError(f"快照缺少必要字段: {key}")

    geom = data["geom"]
    if not isinstance(geom, dict):
        raise ValueError("快照几何格式错误")

    try:
        new_name = str(data["name"])
        new_object_type_id = uuid.UUID(str(data["object_type_id"]))
        new_refs = {}
        for attr in ("layer_id", "region_id", "parent_id", "floor_id"):
            raw = data.get(attr)
            new_refs[attr] = uuid.UUID(str(raw)) if raw else None
        new_geom = WKTElement(shape(geom).wkt, srid=4326)
        local = data.get("local_geom")
        new_local_geom = (
            WKTElement(shape(local).wkt, srid=0) if isinstance(local, dict) else None
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"快照数据不合法: {exc}") from exc

    obj.name = new_name
    obj.description = data.get("description")
    obj.object_type_id = new_object_type_id
    for attr, value in new_refs.items():
        setattr(obj, attr, value)
    obj.tags = list(data.get("tags") or [])
    obj.style = dict(data.get("style") or {})
    obj.custom_attributes = dict(data.get("custom_attributes") or {})
    if data.get("visibility"):
        obj.visibility = str(data["visibility"])
    if data.get("status"):
        obj.status = str(data["status"])
    obj.geom = new_geom
    obj.local_geom = new_local_geom
