"""GeoJSON 几何校验与转换（详细设计 4.4）。

规则：
- 存储坐标系一律 WGS84（lng ∈ [-180,180]，lat ∈ [-90,90]）；超出范围抛 SRID_MISMATCH（如经纬度写反）。
- 面：外环/内环至少 4 个坐标且首尾闭合；自相交或拓扑非法抛 GEOMETRY_INVALID，
  details 含原因与首个问题坐标（可定位时）。
- 输出：DB 几何 → GeoJSON Geometry dict（浮点坐标）。
"""

from __future__ import annotations

import json
import math
from typing import Any, cast

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, MultiPolygon, mapping, shape
from shapely.validation import explain_validity

from app.core.exceptions import GeometryInvalid, SridMismatch


def geom_to_geojson(value: object | None) -> dict | None:
    """DB 几何（WKB/WKT）→ GeoJSON Geometry dict；空几何返回 None。"""
    if value is None:
        return None
    geom = to_shape(cast("WKBElement | WKTElement", value))
    if geom.is_empty:
        return None
    # mapping() 含 tuple 坐标，经 JSON 往返归一为 list
    return json.loads(json.dumps(mapping(geom)))


def _validate_finite(coords: object) -> None:
    """递归校验坐标均为有限数值（用于本地米制坐标，不做经纬度范围限制）。"""
    if not isinstance(coords, (list, tuple)):
        raise GeometryInvalid("geometry.coordinates 格式错误")
    if not coords:
        return
    first = coords[0]
    if isinstance(first, (int, float)) and not isinstance(first, bool):
        if len(coords) < 2:
            raise GeometryInvalid("坐标点至少包含 x 和 y")
        x, y = coords[0], coords[1]
        if not (
            isinstance(x, (int, float))
            and isinstance(y, (int, float))
            and math.isfinite(float(x))
            and math.isfinite(float(y))
        ):
            raise GeometryInvalid("坐标必须为有限数值")
        return
    for child in coords:
        _validate_finite(child)


def _validate_lng_lat(coords: object) -> None:
    """递归校验坐标：有限数值 + WGS84 范围。"""
    if not isinstance(coords, (list, tuple)):
        raise GeometryInvalid("geometry.coordinates 格式错误")
    if not coords:
        return
    first = coords[0]
    if isinstance(first, (int, float)) and not isinstance(first, bool):
        if len(coords) < 2:
            raise GeometryInvalid("坐标点至少包含经度和纬度")
        lng, lat = coords[0], coords[1]
        if not (
            isinstance(lng, (int, float))
            and isinstance(lat, (int, float))
            and math.isfinite(float(lng))
            and math.isfinite(float(lat))
        ):
            raise GeometryInvalid("坐标必须为有限数值")
        if not (-180.0 <= float(lng) <= 180.0) or not (-90.0 <= float(lat) <= 90.0):
            raise SridMismatch("坐标超出 WGS84 范围（经度 ±180、纬度 ±90，请检查经纬度顺序）")
        return
    for child in coords:
        _validate_lng_lat(child)


def _validate_rings(geometry_type: str, coords: object) -> None:
    if not isinstance(coords, (list, tuple)):
        raise GeometryInvalid("geometry.coordinates 格式错误")
    polygons = [coords] if geometry_type == "Polygon" else coords
    if not polygons:
        raise GeometryInvalid("多边形不能为空")
    for polygon in polygons:
        if not isinstance(polygon, (list, tuple)) or not polygon:
            raise GeometryInvalid("多边形环结构错误")
        for ring in polygon:
            if not isinstance(ring, (list, tuple)) or len(ring) < 4:
                raise GeometryInvalid("多边形环至少需要 3 个点并首尾闭合")
            if tuple(ring[0]) != tuple(ring[-1]):
                raise GeometryInvalid("多边形环必须闭合（首尾坐标一致）")


def _validate_line(coords: object) -> None:
    if not isinstance(coords, (list, tuple)) or len(coords) < 2:
        raise GeometryInvalid("线至少需要 2 个点")


def _first_self_intersection(geom: Any) -> tuple[float, float] | None:
    """定位第一个自相交坐标（仅用于失败详情，复杂度 O(n²) 且只在非法时执行）。"""
    polygons: list[Any] = (
        [geom] if getattr(geom, "geom_type", "") == "Polygon" else list(getattr(geom, "geoms", []))
    )
    for polygon in polygons:
        if getattr(polygon, "geom_type", "") != "Polygon":
            continue
        rings = [polygon.exterior, *polygon.interiors]
        for ring in rings:
            ring_coords = list(ring.coords)
            segments = [
                LineString([ring_coords[i], ring_coords[i + 1]])
                for i in range(len(ring_coords) - 1)
            ]
            count = len(segments)
            for i in range(count):
                for j in range(i + 2, count):
                    if i == 0 and j == count - 1:
                        continue
                    inter = segments[i].intersection(segments[j])
                    if inter.is_empty:
                        continue
                    if inter.geom_type == "Point":
                        return float(inter.x), float(inter.y)
                    if inter.geom_type == "MultiPoint":
                        point = inter.geoms[0]
                        return float(point.x), float(point.y)
                    point = inter.representative_point()
                    return float(point.x), float(point.y)
    return None


def geojson_to_wkt(
    data: object,
    *,
    allowed_types: set[str],
    force_multipolygon: bool = False,
    srid: int = 4326,
) -> WKTElement:
    """校验 GeoJSON Geometry 并转为 WKTElement（默认 WGS84）。"""
    if not isinstance(data, dict):
        raise GeometryInvalid("geometry 必须为 GeoJSON Geometry 对象")
    geometry_type = data.get("type")
    if geometry_type not in allowed_types:
        expected = "/".join(sorted(allowed_types))
        raise GeometryInvalid(f"geometry.type 必须为 {expected}")
    coords = data.get("coordinates")
    if not isinstance(coords, (list, tuple)):
        raise GeometryInvalid("geometry.coordinates 缺失或格式错误")

    if geometry_type in ("Polygon", "MultiPolygon"):
        _validate_rings(geometry_type, coords)
    elif geometry_type == "LineString":
        _validate_line(coords)
    elif geometry_type == "MultiLineString":
        if not isinstance(coords, (list, tuple)) or not coords:
            raise GeometryInvalid("多线不能为空")
        for line in coords:
            _validate_line(line)
    if srid == 4326:
        _validate_lng_lat(coords)
    else:
        _validate_finite(coords)

    try:
        geom = shape(data)
    except Exception as exc:  # noqa: BLE001 - shapely 对畸形结构可能抛多种异常
        raise GeometryInvalid("geometry 结构不合法") from exc
    if geom.is_empty:
        raise GeometryInvalid("geometry 不能为空")
    if not geom.is_valid:
        details: dict[str, object] = {"reason": explain_validity(geom)}
        point = _first_self_intersection(geom)
        if point is not None:
            details["coordinate"] = [round(point[0], 7), round(point[1], 7)]
        raise GeometryInvalid("几何数据不合法（自相交或拓扑错误）", details=details)
    if force_multipolygon and geom.geom_type == "Polygon":
        geom = MultiPolygon([geom])
    return WKTElement(geom.wkt, srid=srid)
