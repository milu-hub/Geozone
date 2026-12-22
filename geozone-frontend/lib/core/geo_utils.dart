import 'dart:math' as math;
import 'dart:ui';

/// WGS84 经纬度（存储与接口一律 WGS84，GCJ-02 仅在接入底图时于展示层转换）。
class LatLng {
  const LatLng(this.lat, this.lng);

  final double lat;
  final double lng;

  @override
  bool operator ==(Object other) =>
      other is LatLng && other.lat == lat && other.lng == lng;

  @override
  int get hashCode => Object.hash(lat, lng);

  @override
  String toString() =>
      'LatLng(${lat.toStringAsFixed(6)}, ${lng.toStringAsFixed(6)})';
}

LatLng? positionToLatLng(Object? position) {
  if (position is! List || position.length < 2) {
    return null;
  }
  final lng = position[0];
  final lat = position[1];
  if (lng is! num || lat is! num) {
    return null;
  }
  final latValue = lat.toDouble();
  final lngValue = lng.toDouble();
  if (latValue < -90 ||
      latValue > 90 ||
      lngValue < -180 ||
      lngValue > 180 ||
      latValue.isNaN ||
      lngValue.isNaN) {
    return null;
  }
  return LatLng(latValue, lngValue);
}

/// 递归提取 GeoJSON 几何（Point/LineString/Polygon/Multi*/GeometryCollection）的全部坐标点。
Iterable<LatLng> geometryLatLngs(Object? geometry) sync* {
  if (geometry is! Map) {
    return;
  }
  final type = geometry['type'];
  final coordinates = geometry['coordinates'];
  switch (type) {
    case 'Point':
      final point = positionToLatLng(coordinates);
      if (point != null) {
        yield point;
      }
    case 'MultiPoint':
    case 'LineString':
      if (coordinates is List) {
        for (final item in coordinates) {
          final point = positionToLatLng(item);
          if (point != null) {
            yield point;
          }
        }
      }
    case 'MultiLineString':
    case 'Polygon':
      if (coordinates is List) {
        for (final ring in coordinates) {
          if (ring is List) {
            for (final item in ring) {
              final point = positionToLatLng(item);
              if (point != null) {
                yield point;
              }
            }
          }
        }
      }
    case 'MultiPolygon':
      if (coordinates is List) {
        for (final polygon in coordinates) {
          if (polygon is List) {
            for (final ring in polygon) {
              if (ring is List) {
                for (final item in ring) {
                  final point = positionToLatLng(item);
                  if (point != null) {
                    yield point;
                  }
                }
              }
            }
          }
        }
      }
    case 'GeometryCollection':
      final geometries = geometry['geometries'];
      if (geometries is List) {
        for (final child in geometries) {
          yield* geometryLatLngs(child);
        }
      }
  }
}

/// 几何外包框中心，用作标签锚点/默认落点。
LatLng? geometryAnchor(Object? geometry) {
  final points = geometryLatLngs(geometry).toList();
  if (points.isEmpty) {
    return null;
  }
  var minLat = points.first.lat;
  var maxLat = points.first.lat;
  var minLng = points.first.lng;
  var maxLng = points.first.lng;
  for (final point in points.skip(1)) {
    minLat = math.min(minLat, point.lat);
    maxLat = math.max(maxLat, point.lat);
    minLng = math.min(minLng, point.lng);
    maxLng = math.max(maxLng, point.lng);
  }
  return LatLng((minLat + maxLat) / 2, (minLng + maxLng) / 2);
}

/// 按对象类型几何类别生成快速创建几何（点/线/面），面与线在默认落点附近生成。
Map<String, dynamic> quickGeometryFor(String geometryKind, LatLng center) {
  switch (geometryKind) {
    case 'line':
      return {
        'type': 'LineString',
        'coordinates': [
          [center.lng, center.lat],
          [center.lng + 0.001, center.lat + 0.001],
        ],
      };
    case 'polygon':
      const delta = 0.0005;
      return {
        'type': 'Polygon',
        'coordinates': [
          [
            [center.lng - delta, center.lat - delta],
            [center.lng + delta, center.lat - delta],
            [center.lng + delta, center.lat + delta],
            [center.lng - delta, center.lat + delta],
            [center.lng - delta, center.lat - delta],
          ],
        ],
      };
    case 'point':
    case 'any':
    default:
      return {
        'type': 'Point',
        'coordinates': [center.lng, center.lat],
      };
  }
}

class GeoBounds {
  const GeoBounds({
    required this.minLat,
    required this.minLng,
    required this.maxLat,
    required this.maxLng,
  });

  final double minLat;
  final double minLng;
  final double maxLat;
  final double maxLng;

  static GeoBounds? fromPoints(Iterable<LatLng> points) {
    LatLng? first;
    var minLat = 0.0;
    var maxLat = 0.0;
    var minLng = 0.0;
    var maxLng = 0.0;
    for (final point in points) {
      if (first == null) {
        first = point;
        minLat = point.lat;
        maxLat = point.lat;
        minLng = point.lng;
        maxLng = point.lng;
        continue;
      }
      minLat = math.min(minLat, point.lat);
      maxLat = math.max(maxLat, point.lat);
      minLng = math.min(minLng, point.lng);
      maxLng = math.max(maxLng, point.lng);
    }
    if (first == null) {
      return null;
    }
    return GeoBounds(
      minLat: minLat,
      minLng: minLng,
      maxLat: maxLat,
      maxLng: maxLng,
    );
  }
}

/// 平面投影：经度按中纬度余弦压缩，等比适配到画布并留白。
class MapProjection {
  MapProjection._(
    this.bounds,
    this.size,
    this._scale,
    this._offsetX,
    this._offsetY,
    this._cosLat,
  );

  factory MapProjection.fit(
    GeoBounds source,
    Size size, {
    double padding = 36,
  }) {
    const minSpan = 0.002;
    var minLat = source.minLat;
    var maxLat = source.maxLat;
    var minLng = source.minLng;
    var maxLng = source.maxLng;
    if (maxLat - minLat < minSpan) {
      final center = (minLat + maxLat) / 2;
      minLat = center - minSpan / 2;
      maxLat = center + minSpan / 2;
    }
    if (maxLng - minLng < minSpan) {
      final center = (minLng + maxLng) / 2;
      minLng = center - minSpan / 2;
      maxLng = center + minSpan / 2;
    }
    final bounds = GeoBounds(
      minLat: minLat,
      minLng: minLng,
      maxLat: maxLat,
      maxLng: maxLng,
    );
    final width = math.max(size.width, 1.0);
    final height = math.max(size.height, 1.0);
    final midLat = (minLat + maxLat) / 2 * math.pi / 180;
    final cosLat = math.max(math.cos(midLat).abs(), 0.01);
    final worldWidth = (maxLng - minLng) * cosLat;
    final worldHeight = maxLat - minLat;
    final availableWidth = math.max(width - padding * 2, 1.0);
    final availableHeight = math.max(height - padding * 2, 1.0);
    final scale = math.min(
      availableWidth / worldWidth,
      availableHeight / worldHeight,
    );
    final contentWidth = worldWidth * scale;
    final contentHeight = worldHeight * scale;
    return MapProjection._(
      bounds,
      size,
      scale,
      (width - contentWidth) / 2,
      (height - contentHeight) / 2,
      cosLat,
    );
  }

  final GeoBounds bounds;
  final Size size;
  final double _scale;
  final double _offsetX;
  final double _offsetY;
  final double _cosLat;

  Offset project(LatLng point) {
    final x = (point.lng - bounds.minLng) * _cosLat * _scale + _offsetX;
    final y = (bounds.maxLat - point.lat) * _scale + _offsetY;
    return Offset(x, y);
  }

  LatLng unproject(Offset offset) {
    final lng = (offset.dx - _offsetX) / (_scale * _cosLat) + bounds.minLng;
    final lat = bounds.maxLat - (offset.dy - _offsetY) / _scale;
    return LatLng(lat, lng);
  }
}

/// 将 LineString 坐标数组投影为画布点列。
List<Offset> projectLineCoordinates(Object? coordinates, MapProjection projection) {
  final result = <Offset>[];
  if (coordinates is! List) {
    return result;
  }
  for (final item in coordinates) {
    final latLng = positionToLatLng(item);
    if (latLng != null) {
      result.add(projection.project(latLng));
    }
  }
  return result;
}

/// 将 Polygon 坐标（环的数组）投影为画布环列表。
List<List<Offset>> projectPolygonCoordinates(
  Object? coordinates,
  MapProjection projection,
) {
  final rings = <List<Offset>>[];
  if (coordinates is! List) {
    return rings;
  }
  for (final ring in coordinates) {
    if (ring is! List) {
      continue;
    }
    final projected = <Offset>[];
    for (final item in ring) {
      final latLng = positionToLatLng(item);
      if (latLng != null) {
        projected.add(projection.project(latLng));
      }
    }
    if (projected.isNotEmpty) {
      rings.add(projected);
    }
  }
  return rings;
}

/// 将 MultiPolygon 坐标投影为多边形列表（每个多边形为环列表）。
List<List<List<Offset>>> projectMultiPolygonCoordinates(
  Object? coordinates,
  MapProjection projection,
) {
  final polygons = <List<List<Offset>>>[];
  if (coordinates is! List) {
    return polygons;
  }
  for (final polygon in coordinates) {
    final rings = projectPolygonCoordinates(polygon, projection);
    if (rings.isNotEmpty) {
      polygons.add(rings);
    }
  }
  return polygons;
}

bool _pointInRing(Offset point, List<Offset> ring) {
  if (ring.length < 3) {
    return false;
  }
  var inside = false;
  for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    final a = ring[i];
    final b = ring[j];
    final intersects =
        ((a.dy > point.dy) != (b.dy > point.dy)) &&
        (point.dx <
            (b.dx - a.dx) * (point.dy - a.dy) / (b.dy - a.dy) + a.dx);
    if (intersects) {
      inside = !inside;
    }
  }
  return inside;
}

/// 点是否位于多边形内（支持内环挖洞，环按 GeoJSON 顺序：首环外环）。
bool pointInPolygon(Offset point, List<List<Offset>> rings) {
  if (rings.isEmpty || !_pointInRing(point, rings.first)) {
    return false;
  }
  for (var i = 1; i < rings.length; i++) {
    if (_pointInRing(point, rings[i])) {
      return false;
    }
  }
  return true;
}

double distanceToSegment(Offset point, Offset a, Offset b) {
  final ab = b - a;
  final lengthSquared = ab.dx * ab.dx + ab.dy * ab.dy;
  if (lengthSquared == 0) {
    return (point - a).distance;
  }
  final ap = point - a;
  final t = ((ap.dx * ab.dx + ap.dy * ab.dy) / lengthSquared).clamp(0.0, 1.0);
  final projection = Offset(a.dx + ab.dx * t, a.dy + ab.dy * t);
  return (point - projection).distance;
}

double distanceToPolyline(Offset point, List<Offset> line) {
  if (line.isEmpty) {
    return double.infinity;
  }
  if (line.length == 1) {
    return (point - line.first).distance;
  }
  var best = double.infinity;
  for (var i = 0; i < line.length - 1; i++) {
    best = math.min(best, distanceToSegment(point, line[i], line[i + 1]));
  }
  return best;
}

double distanceToRings(Offset point, List<List<Offset>> rings) {
  var best = double.infinity;
  for (final ring in rings) {
    if (ring.isEmpty) {
      continue;
    }
    for (var i = 0; i < ring.length; i++) {
      final a = ring[i];
      final b = ring[(i + 1) % ring.length];
      best = math.min(best, distanceToSegment(point, a, b));
    }
  }
  return best;
}
