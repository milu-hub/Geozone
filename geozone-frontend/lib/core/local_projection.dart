import 'dart:math' as math;
import 'dart:ui';

/// 楼层本地平面坐标（米制，x 向东/右，y 向北/上）。
class LocalPoint {
  const LocalPoint(this.x, this.y);

  final double x;
  final double y;

  @override
  bool operator ==(Object other) =>
      other is LocalPoint && other.x == x && other.y == y;

  @override
  int get hashCode => Object.hash(x, y);

  @override
  String toString() =>
      'LocalPoint(${x.toStringAsFixed(2)}, ${y.toStringAsFixed(2)})';
}

class LocalBounds {
  const LocalBounds({
    required this.minX,
    required this.minY,
    required this.maxX,
    required this.maxY,
  });

  final double minX;
  final double minY;
  final double maxX;
  final double maxY;

  double get width => maxX - minX;
  double get height => maxY - minY;

  static LocalBounds? fromPoints(Iterable<LocalPoint> points) {
    LocalPoint? first;
    var minX = 0.0;
    var maxX = 0.0;
    var minY = 0.0;
    var maxY = 0.0;
    for (final point in points) {
      if (!point.x.isFinite || !point.y.isFinite) {
        continue;
      }
      if (first == null) {
        first = point;
        minX = point.x;
        maxX = point.x;
        minY = point.y;
        maxY = point.y;
        continue;
      }
      minX = math.min(minX, point.x);
      maxX = math.max(maxX, point.x);
      minY = math.min(minY, point.y);
      maxY = math.max(maxY, point.y);
    }
    if (first == null) {
      return null;
    }
    return LocalBounds(minX: minX, minY: minY, maxX: maxX, maxY: maxY);
  }

  LocalBounds merge(LocalBounds other) {
    return LocalBounds(
      minX: math.min(minX, other.minX),
      minY: math.min(minY, other.minY),
      maxX: math.max(maxX, other.maxX),
      maxY: math.max(maxY, other.maxY),
    );
  }
}

/// 解析 [x, y] 本地坐标（米）。
LocalPoint? localPointFromPosition(Object? position) {
  if (position is! List || position.length < 2) {
    return null;
  }
  final rawX = position[0];
  final rawY = position[1];
  if (rawX is! num || rawY is! num) {
    return null;
  }
  final x = rawX.toDouble();
  final y = rawY.toDouble();
  if (!x.isFinite || !y.isFinite) {
    return null;
  }
  return LocalPoint(x, y);
}

List<LocalPoint> localLineFromCoordinates(Object? coordinates) {
  if (coordinates is! List) {
    return const <LocalPoint>[];
  }
  final result = <LocalPoint>[];
  for (final item in coordinates) {
    final point = localPointFromPosition(item);
    if (point != null) {
      result.add(point);
    }
  }
  return result;
}

/// 解析 local_geometry（Point / LineString / Polygon / Multi*）的全部点。
Iterable<LocalPoint> localPointsFromGeometry(Map<String, dynamic>? geometry) sync* {
  if (geometry == null) {
    return;
  }
  final type = geometry['type'];
  final coordinates = geometry['coordinates'];
  if (type == 'Point') {
    final point = localPointFromPosition(coordinates);
    if (point != null) {
      yield point;
    }
    return;
  }
  if (type == 'MultiPoint' || type == 'LineString') {
    yield* localLineFromCoordinates(coordinates);
    return;
  }
  if (type == 'MultiLineString' || type == 'Polygon') {
    if (coordinates is List) {
      for (final ring in coordinates) {
        yield* localLineFromCoordinates(ring);
      }
    }
    return;
  }
  if (type == 'MultiPolygon' && coordinates is List) {
    for (final polygon in coordinates) {
      if (polygon is List) {
        for (final ring in polygon) {
          yield* localLineFromCoordinates(ring);
        }
      }
    }
  }
}

/// 将 Polygon / MultiPolygon 解析为多边形列表（每个多边形为环列表，环保持闭合坐标）。
List<List<List<LocalPoint>>> localPolygonsFromGeometry(
  Map<String, dynamic>? geometry,
) {
  if (geometry == null) {
    return const <List<List<LocalPoint>>>[];
  }
  final type = geometry['type'];
  final coordinates = geometry['coordinates'];
  if (coordinates is! List) {
    return const <List<List<LocalPoint>>>[];
  }
  if (type == 'Polygon') {
    final rings = <List<LocalPoint>>[];
    for (final ring in coordinates) {
      final points = localLineFromCoordinates(ring);
      if (points.isNotEmpty) {
        rings.add(points);
      }
    }
    return rings.isEmpty ? const <List<List<LocalPoint>>>[] : [rings];
  }
  if (type == 'MultiPolygon') {
    final polygons = <List<List<LocalPoint>>>[];
    for (final polygon in coordinates) {
      if (polygon is! List) {
        continue;
      }
      final rings = <List<LocalPoint>>[];
      for (final ring in polygon) {
        final points = localLineFromCoordinates(ring);
        if (points.isNotEmpty) {
          rings.add(points);
        }
      }
      if (rings.isNotEmpty) {
        polygons.add(rings);
      }
    }
    return polygons;
  }
  return const <List<List<LocalPoint>>>[];
}

LocalPoint? localPointFromGeometry(Map<String, dynamic>? geometry) {
  if (geometry == null || geometry['type'] != 'Point') {
    return null;
  }
  return localPointFromPosition(geometry['coordinates']);
}

/// 去掉闭合环末尾与首点重复的点，便于编辑/绘制。
List<LocalPoint> openRing(List<LocalPoint> ring) {
  if (ring.length > 1 && ring.first == ring.last) {
    return ring.sublist(0, ring.length - 1);
  }
  return List<LocalPoint>.of(ring);
}

/// 将编辑用开放顶点环闭合为 GeoJSON Polygon（楼层本地坐标，SRID 0 真值）。
Map<String, dynamic> polygonGeometryFromRing(List<LocalPoint> ring) {
  final open = openRing(ring);
  final closed = <List<double>>[
    for (final point in open) [point.x, point.y],
    if (open.isNotEmpty) [open.first.x, open.first.y],
  ];
  return <String, dynamic>{
    'type': 'Polygon',
    'coordinates': [closed],
  };
}

Map<String, dynamic> pointGeometry(LocalPoint point) {
  return <String, dynamic>{
    'type': 'Point',
    'coordinates': [point.x, point.y],
  };
}

/// 将顶点序列转为 GeoJSON LineString（楼层本地坐标）。
Map<String, dynamic> lineStringGeometryFromPoints(List<LocalPoint> points) {
  return <String, dynamic>{
    'type': 'LineString',
    'coordinates': [
      for (final point in points) [point.x, point.y],
    ],
  };
}

/// 多边形几何的标签/连接线锚点（外包框中心）。
LocalPoint? localGeometryAnchor(Map<String, dynamic>? geometry) {
  final bounds = LocalBounds.fromPoints(localPointsFromGeometry(geometry));
  if (bounds == null) {
    return null;
  }
  return LocalPoint(
    (bounds.minX + bounds.maxX) / 2,
    (bounds.minY + bounds.maxY) / 2,
  );
}

/// 以本地米制坐标与画布尺寸拟合的投影（y 轴向上 ↔ 画布向下翻转）。
class LocalProjection {
  LocalProjection._(
    this.bounds,
    this.size,
    this.scale,
    this._offsetX,
    this._offsetY,
  );

  factory LocalProjection.fit({
    Iterable<LocalPoint> points = const <LocalPoint>[],
    required Size size,
    double? planeWidthM,
    double? planeHeightM,
    double padding = 36,
  }) {
    LocalBounds? bounds;
    if (planeWidthM != null &&
        planeWidthM > 0 &&
        planeHeightM != null &&
        planeHeightM > 0) {
      bounds = LocalBounds(
        minX: 0,
        minY: 0,
        maxX: planeWidthM,
        maxY: planeHeightM,
      );
    }
    final content = LocalBounds.fromPoints(points);
    if (content != null) {
      bounds = bounds == null ? content : bounds.merge(content);
    }
    bounds ??= const LocalBounds(minX: 0, minY: 0, maxX: 10, maxY: 10);

    const minSpan = 1.0;
    var minX = bounds.minX;
    var maxX = bounds.maxX;
    var minY = bounds.minY;
    var maxY = bounds.maxY;
    if (maxX - minX < minSpan) {
      final center = (minX + maxX) / 2;
      minX = center - minSpan / 2;
      maxX = center + minSpan / 2;
    }
    if (maxY - minY < minSpan) {
      final center = (minY + maxY) / 2;
      minY = center - minSpan / 2;
      maxY = center + minSpan / 2;
    }
    final effective = LocalBounds(
      minX: minX,
      minY: minY,
      maxX: maxX,
      maxY: maxY,
    );
    final width = math.max(size.width, 1.0);
    final height = math.max(size.height, 1.0);
    final availableWidth = math.max(width - padding * 2, 1.0);
    final availableHeight = math.max(height - padding * 2, 1.0);
    final scale = math.min(
      availableWidth / effective.width,
      availableHeight / effective.height,
    );
    final contentWidth = effective.width * scale;
    final contentHeight = effective.height * scale;
    return LocalProjection._(
      effective,
      size,
      scale,
      (width - contentWidth) / 2,
      (height - contentHeight) / 2,
    );
  }

  final LocalBounds bounds;
  final Size size;
  final double scale;
  final double _offsetX;
  final double _offsetY;

  Offset toCanvas(LocalPoint point) {
    return Offset(
      (point.x - bounds.minX) * scale + _offsetX,
      (bounds.maxY - point.y) * scale + _offsetY,
    );
  }

  LocalPoint toLocal(Offset offset) {
    return LocalPoint(
      (offset.dx - _offsetX) / scale + bounds.minX,
      bounds.maxY - (offset.dy - _offsetY) / scale,
    );
  }
}

/// 根据每米像素数选择 1/2/5 系列的网格步长（米）。
double niceGridStepMeters(double pixelsPerMeter, {double minPixels = 32}) {
  const steps = <double>[
    0.1,
    0.2,
    0.5,
    1,
    2,
    5,
    10,
    20,
    50,
    100,
    200,
    500,
    1000,
  ];
  for (final step in steps) {
    if (step * pixelsPerMeter >= minPixels) {
      return step;
    }
  }
  return 1000;
}
