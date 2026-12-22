import 'dart:ui';

import 'package:flutter_test/flutter_test.dart';

import 'package:geozone_frontend/core/geo_utils.dart';

void main() {
  group('GeoJSON 解析', () {
    test('positionToLatLng 接受合法坐标并拒绝越界/非法值', () {
      expect(positionToLatLng([120.5, 30.2]), const LatLng(30.2, 120.5));
      expect(positionToLatLng([181.0, 30.0]), isNull);
      expect(positionToLatLng([120.0, 91.0]), isNull);
      expect(positionToLatLng(['x', 30.0]), isNull);
      expect(positionToLatLng([120.0]), isNull);
      expect(positionToLatLng(const [120.0, double.nan]), isNull);
    });

    test('geometryLatLngs 提取 Point/LineString/Polygon/MultiPolygon/GeometryCollection', () {
      final point = <String, dynamic>{
        'type': 'Point',
        'coordinates': [120.0, 30.0],
      };
      expect(geometryLatLngs(point).toList(), [const LatLng(30.0, 120.0)]);

      final line = <String, dynamic>{
        'type': 'LineString',
        'coordinates': [
          [120.0, 30.0],
          [121.0, 31.0],
        ],
      };
      expect(geometryLatLngs(line).length, 2);

      final polygon = <String, dynamic>{
        'type': 'Polygon',
        'coordinates': [
          [
            [120.0, 30.0],
            [120.1, 30.0],
            [120.1, 30.1],
            [120.0, 30.0],
          ],
        ],
      };
      expect(geometryLatLngs(polygon).length, 4);

      final multi = <String, dynamic>{
        'type': 'MultiPolygon',
        'coordinates': [
          [
            [
              [120.0, 30.0],
              [120.1, 30.0],
              [120.1, 30.1],
              [120.0, 30.0],
            ],
          ],
          [
            [
              [121.0, 31.0],
              [121.1, 31.0],
              [121.1, 31.1],
              [121.0, 31.0],
            ],
          ],
        ],
      };
      expect(geometryLatLngs(multi).length, 8);

      final collection = <String, dynamic>{
        'type': 'GeometryCollection',
        'geometries': [point, line],
      };
      expect(geometryLatLngs(collection).length, 3);
      expect(geometryLatLngs(null), isEmpty);
      expect(geometryLatLngs(<String, dynamic>{'type': 'Unknown'}), isEmpty);
    });

    test('geometryAnchor 返回外包框中心', () {
      final geometry = <String, dynamic>{
        'type': 'Polygon',
        'coordinates': [
          [
            [120.0, 30.0],
            [120.2, 30.0],
            [120.2, 30.4],
            [120.0, 30.4],
            [120.0, 30.0],
          ],
        ],
      };
      final anchor = geometryAnchor(geometry)!;
      expect(anchor.lat, closeTo(30.2, 1e-9));
      expect(anchor.lng, closeTo(120.1, 1e-9));
      expect(geometryAnchor(null), isNull);
    });
  });

  group('MapProjection', () {
    const bounds = GeoBounds(
      minLat: 30.0,
      minLng: 120.0,
      maxLat: 30.1,
      maxLng: 120.1,
    );
    const size = Size(800, 600);

    test('投影落在画布内且保持北向朝上', () {
      final projection = MapProjection.fit(bounds, size);
      final southWest = projection.project(const LatLng(30.0, 120.0));
      final northEast = projection.project(const LatLng(30.1, 120.1));
      expect(southWest.dx, greaterThanOrEqualTo(0));
      expect(southWest.dy, lessThanOrEqualTo(size.height));
      expect(northEast.dx, lessThanOrEqualTo(size.width));
      expect(northEast.dy, greaterThanOrEqualTo(0));
      expect(northEast.dx, greaterThan(southWest.dx));
      expect(northEast.dy, lessThan(southWest.dy));
    });

    test('unproject 与 project 互逆', () {
      final projection = MapProjection.fit(bounds, size);
      const sample = LatLng(30.05, 120.05);
      final round = projection.unproject(projection.project(sample));
      expect(round.lat, closeTo(sample.lat, 1e-6));
      expect(round.lng, closeTo(sample.lng, 1e-6));
    });

    test('退化单点外包框扩展为最小跨度', () {
      final projection = MapProjection.fit(
        const GeoBounds(
          minLat: 30.0,
          minLng: 120.0,
          maxLat: 30.0,
          maxLng: 120.0,
        ),
        size,
      );
      final center = projection.project(const LatLng(30.0, 120.0));
      expect(center.dx, closeTo(size.width / 2, 1));
      expect(center.dy, closeTo(size.height / 2, 1));
    });
  });

  group('几何投影与命中', () {
    const bounds = GeoBounds(
      minLat: 30.0,
      minLng: 120.0,
      maxLat: 30.1,
      maxLng: 120.1,
    );
    final projection = MapProjection.fit(bounds, const Size(800, 600));

    test('多边形投影与点包含（含挖洞）', () {
      final outer = projection.project(const LatLng(30.0, 120.0));
      final inner = projection.project(const LatLng(30.1, 120.1));
      final rings = <List<Offset>>[
        [outer, Offset(inner.dx, outer.dy), inner, Offset(outer.dx, inner.dy)],
      ];
      final inside = projection.project(const LatLng(30.05, 120.05));
      expect(pointInPolygon(inside, rings), isTrue);
      expect(pointInPolygon(const Offset(-10, -10), rings), isFalse);

      final holeRings = <List<Offset>>[
        rings.first,
        [
          Offset(inside.dx - 5, inside.dy - 5),
          Offset(inside.dx + 5, inside.dy - 5),
          Offset(inside.dx + 5, inside.dy + 5),
          Offset(inside.dx - 5, inside.dy + 5),
        ],
      ];
      expect(pointInPolygon(inside, holeRings), isFalse);
    });

    test('点到线段/折线/环距离', () {
      expect(distanceToSegment(const Offset(0, 5), Offset.zero, const Offset(10, 0)), closeTo(5, 1e-9));
      expect(distanceToSegment(const Offset(-3, 0), Offset.zero, const Offset(10, 0)), closeTo(3, 1e-9));
      expect(
        distanceToPolyline(const Offset(5, 3), const [Offset(0, 0), Offset(10, 0), Offset(10, 10)]),
        closeTo(3, 1e-9),
      );
      expect(distanceToPolyline(const Offset(0, 0), const [Offset(1, 1)]), closeTo(1.41421356, 1e-6));
      expect(distanceToPolyline(Offset.zero, const []), double.infinity);
      expect(
        distanceToRings(const Offset(5, 3), const [
          [Offset(0, 0), Offset(10, 0), Offset(10, 10), Offset(0, 10)],
        ]),
        closeTo(3, 1e-9),
      );
    });

    test('投影坐标数组辅助函数', () {
      final line = projectLineCoordinates([
        [120.0, 30.0],
        [120.1, 30.1],
        'bad',
      ], projection);
      expect(line.length, 2);
      final polygon = projectPolygonCoordinates([
        [
          [120.0, 30.0],
          [120.05, 30.0],
          [120.05, 30.05],
        ],
      ], projection);
      expect(polygon.length, 1);
      expect(polygon.first.length, 3);
      final multi = projectMultiPolygonCoordinates([
        [
          [
            [120.0, 30.0],
            [120.05, 30.0],
            [120.05, 30.05],
          ],
        ],
      ], projection);
      expect(multi.length, 1);
      expect(projectMultiPolygonCoordinates(null, projection), isEmpty);
    });
  });

  group('quickGeometryFor', () {
    test('按几何类型生成点线面并保持 WGS84 [lng, lat] 顺序', () {
      const center = LatLng(30.0, 120.0);
      final point = quickGeometryFor('point', center);
      expect(point['type'], 'Point');
      expect(point['coordinates'], [120.0, 30.0]);

      final any = quickGeometryFor('any', center);
      expect(any['type'], 'Point');

      final line = quickGeometryFor('line', center);
      expect(line['type'], 'LineString');
      final lineCoords = line['coordinates'] as List<dynamic>;
      expect(lineCoords.length, 2);
      expect((lineCoords.first as List<dynamic>)[0], 120.0);
      expect((lineCoords.first as List<dynamic>)[1], 30.0);

      final polygon = quickGeometryFor('polygon', center);
      expect(polygon['type'], 'Polygon');
      final rings = polygon['coordinates'] as List<dynamic>;
      final ring = rings.first as List<dynamic>;
      expect(ring.length, 5);
      expect(ring.first, ring.last);
    });
  });

  group('GeoBounds', () {
    test('fromPoints 聚合并处理空输入', () {
      expect(GeoBounds.fromPoints(const []), isNull);
      final bounds = GeoBounds.fromPoints(const [
        LatLng(30.0, 120.0),
        LatLng(30.2, 120.4),
        LatLng(29.9, 119.8),
      ])!;
      expect(bounds.minLat, 29.9);
      expect(bounds.maxLat, 30.2);
      expect(bounds.minLng, 119.8);
      expect(bounds.maxLng, 120.4);
    });
  });
}
