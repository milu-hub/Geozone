import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/region.dart';

/// 自绘矢量地图画布（详细设计 10.5）：
/// 区域多边形 + 室外对象（点/线/面）+ 导航室外折线；支持平移/滚轮缩放/点击选中。
class MapCanvas extends StatefulWidget {
  const MapCanvas({
    super.key,
    required this.objects,
    required this.regions,
    this.routeLines = const <List<LatLng>>[],
    this.selectedObjectId,
    this.onSelectObject,
  });

  final List<MapObject> objects;
  final List<Region> regions;
  final List<List<LatLng>> routeLines;
  final String? selectedObjectId;
  final ValueChanged<MapObject?>? onSelectObject;

  @override
  State<MapCanvas> createState() => _MapCanvasState();
}

class _MapCanvasState extends State<MapCanvas> {
  final TransformationController _controller = TransformationController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  List<MapObject> get _drawableObjects {
    return widget.objects
        .where(
          (object) =>
              object.geometry != null &&
              geometryLatLngs(object.geometry).isNotEmpty,
        )
        .toList();
  }

  GeoBounds? _computeBounds(List<MapObject> objects) {
    final points = <LatLng>[];
    for (final region in widget.regions) {
      points.addAll(geometryLatLngs(region.geometry));
    }
    for (final object in objects) {
      points.addAll(geometryLatLngs(object.geometry));
    }
    for (final line in widget.routeLines) {
      points.addAll(line);
    }
    return GeoBounds.fromPoints(points);
  }

  MapObject? _hitTest(
    Offset point,
    MapProjection projection,
    List<MapObject> objects,
  ) {
    for (final object in objects.reversed) {
      final geometry = object.geometry;
      if (geometry != null && _hitGeometry(point, geometry, projection)) {
        return object;
      }
    }
    return null;
  }

  bool _hitGeometry(
    Offset point,
    Map<String, dynamic> geometry,
    MapProjection projection,
  ) {
    final type = geometry['type'];
    final coordinates = geometry['coordinates'];
    switch (type) {
      case 'Point':
        final latLng = positionToLatLng(coordinates);
        return latLng != null &&
            (projection.project(latLng) - point).distance <= 18;
      case 'MultiPoint':
        if (coordinates is List) {
          for (final item in coordinates) {
            final latLng = positionToLatLng(item);
            if (latLng != null &&
                (projection.project(latLng) - point).distance <= 18) {
              return true;
            }
          }
        }
        return false;
      case 'LineString':
        return distanceToPolyline(
              point,
              projectLineCoordinates(coordinates, projection),
            ) <=
            14;
      case 'MultiLineString':
        if (coordinates is List) {
          for (final line in coordinates) {
            if (distanceToPolyline(
                  point,
                  projectLineCoordinates(line, projection),
                ) <=
                14) {
              return true;
            }
          }
        }
        return false;
      case 'Polygon':
        final rings = projectPolygonCoordinates(coordinates, projection);
        return pointInPolygon(point, rings) ||
            distanceToRings(point, rings) <= 10;
      case 'MultiPolygon':
        final polygons = projectMultiPolygonCoordinates(
          coordinates,
          projection,
        );
        for (final rings in polygons) {
          if (pointInPolygon(point, rings) ||
              distanceToRings(point, rings) <= 10) {
            return true;
          }
        }
        return false;
      default:
        return false;
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final drawableObjects = _drawableObjects;
    final bounds = _computeBounds(drawableObjects);
    if (bounds == null) {
      return Container(
        color: scheme.surfaceContainerLowest,
        alignment: Alignment.center,
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.map_outlined, size: 46, color: scheme.outline),
              const SizedBox(height: 10),
              Text(
                '当前项目暂无可在地图展示的室外数据',
                style: TextStyle(color: scheme.onSurfaceVariant),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 4),
              Text(
                '新建一个室外对象后即可在此查看',
                style: TextStyle(color: scheme.outline, fontSize: 12),
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
      );
    }
    return LayoutBuilder(
      builder: (context, constraints) {
        final size = Size(constraints.maxWidth, constraints.maxHeight);
        final projection = MapProjection.fit(bounds, size);
        return ClipRect(
          child: InteractiveViewer(
            transformationController: _controller,
            constrained: false,
            minScale: 1.0,
            maxScale: 12.0,
            boundaryMargin: const EdgeInsets.all(240),
            child: SizedBox(
              width: size.width,
              height: size.height,
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTapUp: (details) {
                  final hit = _hitTest(
                    details.localPosition,
                    projection,
                    drawableObjects,
                  );
                  widget.onSelectObject?.call(hit);
                },
                child: CustomPaint(
                  size: size,
                  painter: _MapPainter(
                    projection: projection,
                    regions: widget.regions,
                    objects: drawableObjects,
                    routeLines: widget.routeLines,
                    selectedObjectId: widget.selectedObjectId,
                    scheme: scheme,
                    textDirection: Directionality.of(context),
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}

class _MapPainter extends CustomPainter {
  _MapPainter({
    required this.projection,
    required this.regions,
    required this.objects,
    required this.routeLines,
    required this.selectedObjectId,
    required this.scheme,
    required this.textDirection,
  });

  final MapProjection projection;
  final List<Region> regions;
  final List<MapObject> objects;
  final List<List<LatLng>> routeLines;
  final String? selectedObjectId;
  final ColorScheme scheme;
  final TextDirection textDirection;

  static const List<Color> _palette = <Color>[
    Color(0xFF2E7D32),
    Color(0xFF1565C0),
    Color(0xFFEF6C00),
    Color(0xFF6A1B9A),
    Color(0xFF00838F),
    Color(0xFFAD1457),
    Color(0xFF5D4037),
  ];

  static const Color _selectedColor = Color(0xFFFF8F00);

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawRect(
      Offset.zero & size,
      Paint()..color = scheme.surfaceContainerLowest,
    );
    _paintGrid(canvas, size);

    for (final region in regions) {
      _paintRegion(canvas, region);
    }

    for (final object in objects) {
      if (object.id == selectedObjectId) {
        continue;
      }
      _paintObject(canvas, object);
    }
    for (final object in objects) {
      if (object.id != selectedObjectId) {
        continue;
      }
      _paintObject(canvas, object);
    }

    for (final line in routeLines) {
      _paintRoute(canvas, line);
    }
  }

  void _paintGrid(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = scheme.outlineVariant.withValues(alpha: 0.35)
      ..strokeWidth = 1;
    const step = 48.0;
    for (var x = step; x < size.width; x += step) {
      canvas.drawLine(Offset(x, 0), Offset(x, size.height), paint);
    }
    for (var y = step; y < size.height; y += step) {
      canvas.drawLine(Offset(0, y), Offset(size.width, y), paint);
    }
  }

  void _paintRegion(Canvas canvas, Region region) {
    final fill = Paint()..color = scheme.primary.withValues(alpha: 0.07);
    final stroke = Paint()
      ..color = scheme.primary.withValues(alpha: 0.45)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.5;
    final geometry = region.geometry;
    if (geometry['type'] == 'MultiPolygon') {
      for (final rings in projectMultiPolygonCoordinates(
        geometry['coordinates'],
        projection,
      )) {
        _paintRings(canvas, rings, fill, stroke);
      }
    } else {
      final rings = projectPolygonCoordinates(geometry['coordinates'], projection);
      _paintRings(canvas, rings, fill, stroke);
    }
    final anchor = geometryAnchor(geometry);
    if (anchor != null) {
      _paintLabel(
        canvas,
        region.name,
        projection.project(anchor),
        textColor: scheme.primary,
        background: scheme.surface.withValues(alpha: 0.86),
      );
    }
  }

  void _paintObject(Canvas canvas, MapObject object) {
    final geometry = object.geometry;
    if (geometry == null) {
      return;
    }
    final selected = object.id == selectedObjectId;
    final baseColor =
        _palette[object.objectTypeId.hashCode.abs() % _palette.length];
    final color = selected ? _selectedColor : baseColor;
    final fill = Paint()..color = color.withValues(alpha: selected ? 0.35 : 0.22);
    final stroke = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = selected ? 4 : 2;
    final type = geometry['type'];
    final coordinates = geometry['coordinates'];
    switch (type) {
      case 'Point':
        final latLng = positionToLatLng(coordinates);
        if (latLng != null) {
          _paintPoint(canvas, projection.project(latLng), color, selected);
        }
      case 'MultiPoint':
        if (coordinates is List) {
          for (final item in coordinates) {
            final latLng = positionToLatLng(item);
            if (latLng != null) {
              _paintPoint(canvas, projection.project(latLng), color, selected);
            }
          }
        }
      case 'LineString':
        _paintPolyline(
          canvas,
          projectLineCoordinates(coordinates, projection),
          stroke,
          casing: selected,
        );
      case 'MultiLineString':
        if (coordinates is List) {
          for (final line in coordinates) {
            _paintPolyline(
              canvas,
              projectLineCoordinates(line, projection),
              stroke,
              casing: selected,
            );
          }
        }
      case 'Polygon':
        _paintRings(
          canvas,
          projectPolygonCoordinates(coordinates, projection),
          fill,
          stroke,
        );
      case 'MultiPolygon':
        for (final rings in projectMultiPolygonCoordinates(
          coordinates,
          projection,
        )) {
          _paintRings(canvas, rings, fill, stroke);
        }
    }
    final anchor = geometryAnchor(geometry);
    if (anchor != null && (selected || objects.length <= 60)) {
      final position = projection.project(anchor);
      _paintLabel(
        canvas,
        object.name,
        selected ? position.translate(0, -20) : position.translate(0, -15),
        textColor: selected ? const Color(0xFF4E342E) : scheme.onSurface,
        background: selected
            ? const Color(0xFFFFE0B2)
            : scheme.surface.withValues(alpha: 0.85),
        bold: selected,
      );
    }
  }

  void _paintPoint(Canvas canvas, Offset point, Color color, bool selected) {
    final radius = selected ? 9.0 : 7.0;
    canvas.drawCircle(point, radius, Paint()..color = color);
    canvas.drawCircle(
      point,
      radius - 3,
      Paint()..color = selected ? const Color(0xFFFFF8E1) : Colors.white,
    );
  }

  void _paintRings(
    Canvas canvas,
    List<List<Offset>> rings,
    Paint fill,
    Paint stroke,
  ) {
    if (rings.isEmpty) {
      return;
    }
    final path = Path()..fillType = PathFillType.evenOdd;
    for (final ring in rings) {
      if (ring.length < 3) {
        continue;
      }
      path.moveTo(ring.first.dx, ring.first.dy);
      for (var i = 1; i < ring.length; i++) {
        path.lineTo(ring[i].dx, ring[i].dy);
      }
      path.close();
    }
    if (path.getBounds().isEmpty) {
      return;
    }
    canvas.drawPath(path, fill);
    canvas.drawPath(path, stroke);
  }

  void _paintPolyline(
    Canvas canvas,
    List<Offset> points,
    Paint stroke, {
    bool casing = false,
  }) {
    if (points.isEmpty) {
      return;
    }
    if (points.length == 1) {
      canvas.drawCircle(points.first, 6, Paint()..color = stroke.color);
      return;
    }
    final path = Path()..moveTo(points.first.dx, points.first.dy);
    for (var i = 1; i < points.length; i++) {
      path.lineTo(points[i].dx, points[i].dy);
    }
    if (casing) {
      canvas.drawPath(
        path,
        Paint()
          ..color = Colors.white.withValues(alpha: 0.9)
          ..style = PaintingStyle.stroke
          ..strokeWidth = stroke.strokeWidth + 3,
      );
    }
    canvas.drawPath(path, stroke);
  }

  void _paintRoute(Canvas canvas, List<LatLng> line) {
    if (line.length < 2) {
      return;
    }
    final points = line.map(projection.project).toList();
    final path = Path()..moveTo(points.first.dx, points.first.dy);
    for (var i = 1; i < points.length; i++) {
      path.lineTo(points[i].dx, points[i].dy);
    }
    canvas.drawPath(
      path,
      Paint()
        ..color = Colors.white.withValues(alpha: 0.9)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 7
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round,
    );
    canvas.drawPath(
      path,
      Paint()
        ..color = const Color(0xFF1565C0)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 4
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round,
    );
  }

  void _paintLabel(
    Canvas canvas,
    String text,
    Offset center, {
    required Color textColor,
    required Color background,
    bool bold = false,
  }) {
    if (text.isEmpty) {
      return;
    }
    final painter = TextPainter(
      text: TextSpan(
        text: text,
        style: TextStyle(
          fontSize: 11,
          color: textColor,
          fontWeight: bold ? FontWeight.w700 : FontWeight.w600,
        ),
      ),
      textDirection: textDirection,
      maxLines: 1,
      ellipsis: '…',
    )..layout(maxWidth: 150);
    final rect = RRect.fromRectAndRadius(
      Rect.fromLTWH(
        center.dx - painter.width / 2 - 4,
        center.dy - painter.height / 2 - 2,
        painter.width + 8,
        painter.height + 4,
      ),
      const Radius.circular(4),
    );
    canvas.drawRRect(rect, Paint()..color = background);
    painter.paint(
      canvas,
      Offset(center.dx - painter.width / 2, center.dy - painter.height / 2),
    );
  }

  @override
  bool shouldRepaint(covariant _MapPainter oldDelegate) {
    return oldDelegate.objects != objects ||
        oldDelegate.regions != regions ||
        oldDelegate.routeLines != routeLines ||
        oldDelegate.selectedObjectId != selectedObjectId ||
        oldDelegate.scheme != scheme ||
        oldDelegate.projection != projection;
  }
}
