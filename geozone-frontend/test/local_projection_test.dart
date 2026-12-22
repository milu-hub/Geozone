import 'dart:ui';

import 'package:flutter_test/flutter_test.dart';

import 'package:geozone_frontend/core/local_projection.dart';

void main() {
  test('localPointFromPosition 解析本地坐标并拒绝非法值', () {
    expect(localPointFromPosition([1.5, -2.0]), const LocalPoint(1.5, -2.0));
    expect(localPointFromPosition([1]), isNull);
    expect(localPointFromPosition(['x', 1]), isNull);
    expect(localPointFromPosition([double.nan, 1]), isNull);
    expect(localPointFromPosition('bad'), isNull);
  });

  test('localPolygonsFromGeometry 支持 Polygon / MultiPolygon', () {
    final polygon = <String, dynamic>{
      'type': 'Polygon',
      'coordinates': [
        [
          [0, 0],
          [4, 0],
          [4, 3],
          [0, 0],
        ],
      ],
    };
    final polygons = localPolygonsFromGeometry(polygon);
    expect(polygons.length, 1);
    expect(polygons.first.length, 1);
    expect(polygons.first.first.length, 4);

    final multi = <String, dynamic>{
      'type': 'MultiPolygon',
      'coordinates': [
        [
          [
            [0, 0],
            [2, 0],
            [2, 2],
            [0, 0],
          ],
        ],
        [
          [
            [10, 10],
            [12, 10],
            [12, 12],
            [10, 10],
          ],
        ],
      ],
    };
    expect(localPolygonsFromGeometry(multi).length, 2);
    expect(localPolygonsFromGeometry(null), isEmpty);
    expect(localPolygonsFromGeometry({'type': 'Point'}), isEmpty);
  });

  test('openRing 去闭合尾点，polygonGeometryFromRing 重新闭合', () {
    const closed = <LocalPoint>[
      LocalPoint(0, 0),
      LocalPoint(2, 0),
      LocalPoint(2, 2),
      LocalPoint(0, 0),
    ];
    final open = openRing(closed);
    expect(open.length, 3);
    expect(open.first, const LocalPoint(0, 0));
    expect(open.last, const LocalPoint(2, 2));

    final geometry = polygonGeometryFromRing(open);
    expect(geometry['type'], 'Polygon');
    final rings = geometry['coordinates'] as List;
    final ring = rings.first as List;
    expect(ring.length, 4);
    expect(ring.first, ring.last);
    expect(ring.first, [0.0, 0.0]);

    // 已是开放环时不重复闭合
    final openGeometry = polygonGeometryFromRing(open);
    expect((openGeometry['coordinates'] as List).first, isA<List>());
    expect(((openGeometry['coordinates'] as List).first as List).length, 4);
  });

  test('localGeometryAnchor 返回几何外包框中心', () {
    final anchor = localGeometryAnchor({
      'type': 'Polygon',
      'coordinates': [
        [
          [0, 0],
          [10, 0],
          [10, 6],
          [0, 6],
          [0, 0],
        ],
      ],
    });
    expect(anchor, const LocalPoint(5, 3));
    expect(localGeometryAnchor(null), isNull);
  });

  test('LocalProjection 按平面尺寸适配且 y 轴翻转、可逆', () {
    const size = Size(800, 600);
    final projection = LocalProjection.fit(
      points: const [LocalPoint(2, 2), LocalPoint(8, 6)],
      size: size,
      planeWidthM: 10,
      planeHeightM: 8,
    );
    final origin = projection.toCanvas(const LocalPoint(0, 0));
    final topRight = projection.toCanvas(const LocalPoint(10, 8));
    expect(origin.dx, greaterThanOrEqualTo(0));
    expect(origin.dy, lessThanOrEqualTo(size.height));
    expect(topRight.dx, lessThanOrEqualTo(size.width));
    expect(topRight.dy, greaterThanOrEqualTo(0));
    // y 向上 → 画布 y 更小
    expect(topRight.dy, lessThan(origin.dy));
    expect(topRight.dx, greaterThan(origin.dx));
    // 中心点在画布中心
    final center = projection.toCanvas(const LocalPoint(5, 4));
    expect(center.dx, closeTo(size.width / 2, 1));
    expect(center.dy, closeTo(size.height / 2, 1));

    final round = projection.toLocal(projection.toCanvas(const LocalPoint(3, 7)));
    expect(round.x, closeTo(3, 1e-6));
    expect(round.y, closeTo(7, 1e-6));
  });

  test('LocalProjection 内容超出平面尺寸时合并范围不裁切', () {
    final projection = LocalProjection.fit(
      points: const [LocalPoint(-5, -2), LocalPoint(15, 12)],
      size: const Size(400, 400),
      planeWidthM: 10,
      planeHeightM: 8,
    );
    expect(projection.bounds.minX, -5);
    expect(projection.bounds.maxX, 15);
    expect(projection.bounds.minY, -2);
    expect(projection.bounds.maxY, 12);
    final p = projection.toCanvas(const LocalPoint(-5, -2));
    expect(p.dx, greaterThanOrEqualTo(0));
    expect(p.dy, lessThanOrEqualTo(400));
  });

  test('无平面尺寸/无内容时使用默认范围，单点扩展最小跨度', () {
    final empty = LocalProjection.fit(size: const Size(400, 300));
    expect(empty.bounds.width, 10);
    expect(empty.bounds.height, 10);
    final single = LocalProjection.fit(
      points: const [LocalPoint(5, 5)],
      size: const Size(400, 300),
    );
    expect(single.bounds.width, greaterThanOrEqualTo(1));
    expect(single.bounds.height, greaterThanOrEqualTo(1));
    final center = single.toCanvas(const LocalPoint(5, 5));
    expect(center.dx, closeTo(200, 1));
    expect(center.dy, closeTo(150, 1));
  });

  test('niceGridStepMeters 选择 1/2/5 系列步长', () {
    expect(niceGridStepMeters(100), 0.5);
    expect(niceGridStepMeters(30), 2);
    expect(niceGridStepMeters(5), 10);
    expect(niceGridStepMeters(0.01), 1000);
  });

  test('pointGeometry 生成本地 Point', () {
    final geometry = pointGeometry(const LocalPoint(3.5, 4.5));
    expect(geometry['type'], 'Point');
    expect(geometry['coordinates'], [3.5, 4.5]);
  });
}
