"""空间几何与楼层锚定单元测试（详细设计 4.4）。"""

from __future__ import annotations

import pytest
from shapely.geometry import LineString, Point, Polygon

from app.core.exceptions import GeometryInvalid, SridMismatch
from app.spatial.anchor import affine_params, local_to_wgs84
from app.spatial.geometry import geojson_to_wkt, geom_to_geojson


def test_affine_anchor_transforms_local_to_wgs84():
    anchor = {"a": 1e-5, "b": 0, "c": 120.0, "d": 0, "e": 1e-5, "f": 30.0}
    assert affine_params(anchor) == (1e-5, 0.0, 120.0, 0.0, 1e-5, 30.0)
    transformed = local_to_wgs84(anchor, Point(10, 20))
    assert transformed.x == pytest.approx(120.0001, abs=1e-9)
    assert transformed.y == pytest.approx(30.0002, abs=1e-9)


def test_two_control_points_similarity_transform():
    # 本地 (0,0) → (120,30)；本地 (100,0) → (120.001,30)（东向 100m 对应 0.001° 经度）
    anchor = [
        {"local": {"x": 0, "y": 0}, "global": {"lat": 30.0, "lng": 120.0}},
        {"local": {"x": 100, "y": 0}, "global": {"lat": 30.0, "lng": 120.001}},
    ]
    a, b, c, d, e, f = affine_params(anchor)
    assert a == pytest.approx(1e-5)
    assert abs(b) < 1e-9
    assert c == pytest.approx(120.0)
    assert abs(d) < 1e-9
    assert e == pytest.approx(1e-5)
    assert f == pytest.approx(30.0)

    transformed = local_to_wgs84(anchor, Point(50, 100))
    assert transformed.x == pytest.approx(120.0005, abs=1e-9)
    assert transformed.y == pytest.approx(30.001, abs=1e-9)


def test_three_control_points_affine_fit():
    # 任意可逆仿射：lng = 120 + 1e-5*x + 2e-6*y；lat = 30 + 3e-6*x + 1e-5*y
    anchor = []
    for x, y in [(0, 0), (100, 0), (0, 100)]:
        anchor.append(
            {
                "local": {"x": x, "y": y},
                "global": {
                    "lng": 120 + 1e-5 * x + 2e-6 * y,
                    "lat": 30 + 3e-6 * x + 1e-5 * y,
                },
            }
        )
    a, b, c, d, e, f = affine_params(anchor)
    assert a == pytest.approx(1e-5)
    assert b == pytest.approx(2e-6)
    assert c == pytest.approx(120.0)
    assert d == pytest.approx(3e-6)
    assert e == pytest.approx(1e-5)
    assert f == pytest.approx(30.0)
    transformed = local_to_wgs84(anchor, Point(25, 40))
    assert transformed.x == pytest.approx(120 + 1e-5 * 25 + 2e-6 * 40, abs=1e-9)
    assert transformed.y == pytest.approx(30 + 3e-6 * 25 + 1e-5 * 40, abs=1e-9)


def test_invalid_anchor_raises():
    with pytest.raises(ValueError):
        affine_params({"a": 1})
    with pytest.raises(ValueError):
        affine_params([{"local": {"x": 0, "y": 0}, "global": {"lat": 30, "lng": 120}}])
    with pytest.raises(ValueError):
        affine_params("bad-anchor")
    with pytest.raises(ValueError):
        # 控制点共线无法拟合
        affine_params(
            [
                {"local": {"x": 0, "y": 0}, "global": {"lat": 30, "lng": 120}},
                {"local": {"x": 1, "y": 1}, "global": {"lat": 30.1, "lng": 120.1}},
                {"local": {"x": 2, "y": 2}, "global": {"lat": 30.2, "lng": 120.2}},
            ]
        )


def test_geometry_roundtrip_and_srid_zero_allows_meter_coords():
    wkt = geojson_to_wkt(
        {"type": "Polygon", "coordinates": [[[0, 0], [300, 0], [300, 200], [0, 200], [0, 0]]]},
        allowed_types={"Polygon"},
        srid=0,
    )
    geo = geom_to_geojson(wkt)
    assert geo is not None
    assert geo["type"] == "Polygon"
    assert geo["coordinates"][0][1] == [300.0, 0.0]

    with pytest.raises(SridMismatch):
        geojson_to_wkt(
            {"type": "Point", "coordinates": [30, 120]}, allowed_types={"Point"}
        )
    with pytest.raises(GeometryInvalid):
        geojson_to_wkt(
            {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 1]]]},
            allowed_types={"Polygon"},
        )
    # 线至少 2 点
    with pytest.raises(GeometryInvalid):
        geojson_to_wkt({"type": "LineString", "coordinates": [[0, 0]]}, allowed_types={"LineString"})
    ident_anchor = {"a": 1, "b": 0, "c": 0, "d": 0, "e": 1, "f": 0}
    assert isinstance(local_to_wgs84(ident_anchor, LineString([(0, 0), (5, 5)])), LineString)
    assert isinstance(local_to_wgs84(ident_anchor, Polygon([(0, 0), (1, 0), (1, 1)])), Polygon)
