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
    this.drawKind,
    this.draftPoints = const <LatLng>[],
    this.editableKind,
    this.editablePoints = const <LatLng>[],
    this.onCanvasTap,
    this.onVertexDragEnd,
    this.onBackgroundTap,
  });

  final List<MapObject> objects;
  final List<Region> regions;
  final List<List<LatLng>> routeLines;
  final String? selectedObjectId;
  final ValueChanged<MapObject?>? onSelectObject;

  /// 绘制模式几何类型（point/line/polygon），非空表示正在绘制。
  final String? drawKind;
  final List<LatLng> draftPoints;

  /// 编辑模式：可拖拽顶点类型与顶点（点/开环线/开环面）。
  final String? editableKind;
  final List<LatLng> editablePoints;

  final ValueChanged<LatLng>? onCanvasTap;
  final void Function(int index, LatLng point)? onVertexDragEnd;
  final VoidCallback? onBackgroundTap;

  @override
  State<MapCanvas> createState() => _MapCanvasState();
}

class _MapCanvasState extends State<MapCanvas> {
  final TransformationController _controller = TransformationController();
  int? _dragVertexIndex;
  LatLng? _dragPoint;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  bool get _interactiveEditing =>
      widget.drawKind != null || widget.editableKind != null;

  int? _hitVertex(Offset point, MapProjection projection) {
    if (widget.editableKind == null) {
      return null;
    }
    var bestIndex = -1;
    var bestDistance = 16.0;
    for (var i = 0; i < widget.editablePoints.length; i++) {
      final distance =
          (projection.project(widget.editablePoints[i]) - point).distance;
      if (distance <= bestDistance) {
        bestDistance = distance;
        bestIndex = i;
      }
    }
    return bestIndex >= 0 ? bestIndex : null;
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
            panEnabled: !_interactiveEditing,
            scaleEnabled: true,
            boundaryMargin: const EdgeInsets.all(240),
            child: SizedBox(
              width: size.width,
              height: size.height,
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTapUp: (details) {
                  final local = details.localPosition;
                  if (widget.drawKind != null) {
                    widget.onCanvasTap?.call(projection.unproject(local));
                    return;
                  }
                  if (widget.editableKind != null) {
                    final hit = _hitTest(
                      local,
                      projection,
                      drawableObjects,
                    );
                    if (hit != null) {
                      widget.onSelectObject?.call(hit);
                    } else {
                      widget.onBackgroundTap?.call();
                    }
                    return;
                  }
                  final hit = _hitTest(
                    local,
                    projection,
                    drawableObjects,
                  );
                  widget.onSelectObject?.call(hit);
                },
                onPanStart: (details) {
                  if (widget.editableKind == null) {
                    return;
                  }
                  final index = _hitVertex(
                    details.localPosition,
                    projection,
                  );
                  setState(() {
                    _dragVertexIndex = index;
                    _dragPoint = index == null
                        ? null
                        : projection.unproject(details.localPosition);
                  });
                },
                onPanUpdate: (details) {
                  if (_dragVertexIndex == null) {
                    return;
                  }
                  setState(() {
                    _dragPoint = projection.unproject(details.localPosition);
                  });
                },
                onPanEnd: (_) {
                  final index = _dragVertexIndex;
                  final point = _dragPoint;
                  if (index != null && point != null) {
                    widget.onVertexDragEnd?.call(index, point);
                  }
                  setState(() {
                    _dragVertexIndex = null;
                    _dragPoint = null;
                  });
                },
                child: CustomPaint(
                  size: size,
                  painter: _MapPainter(
                    projection: projection,
                    regions: widget.regions,
                    objects: drawableObjects,
                    routeLines: widget.routeLines,
                    selectedObjectId: widget.selectedObjectId,
                    drawKind: widget.drawKind,
                    draftPoints: widget.draftPoints,
                    editableKind: widget.editableKind,
                    editablePoints: widget.editablePoints,
                    dragVertexIndex: _dragVertexIndex,
                    dragPoint: _dragPoint,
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
    this.drawKind,
    this.draftPoints = const <LatLng>[],
    this.editableKind,
    this.editablePoints = const <LatLng>[],
    this.dragVertexIndex,
    this.dragPoint,
    required this.scheme,
    required this.textDirection,
  });

  final MapProjection projection;
  final List<Region> regions;
  final List<MapObject> objects;
  final List<List<LatLng>> routeLines;
  final String? selectedObjectId;
  final String? drawKind;
  final List<LatLng> draftPoints;
  final String? editableKind;
  final List<LatLng> editablePoints;
  final int? dragVertexIndex;
  final LatLng? dragPoint;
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

    _paintDraft(canvas);
    _paintEditableVertices(canvas);

    for (final line in routeLines) {
      _paintRoute(canvas, line);
    }
  }

  static const Color _drawColor = Color(0xFF1E88E5);

  void _paintDraft(Canvas canvas) {
    final kind = drawKind;
    if (kind == null) {
      return;
    }
    final points = draftPoints.map(projection.project).toList();
    final vertexPaint = Paint()..color = _drawColor;
    if (kind == 'point') {
      if (points.isNotEmpty) {
        canvas.drawCircle(points.first, 7, Paint()..color = _drawColor);
        canvas.drawCircle(
          points.first,
          3,
          Paint()..color = Colors.white,
        );
      }
      return;
    }
    for (final point in points) {
      canvas.drawCircle(point, 4.5, Paint()..color = Colors.white);
      canvas.drawCircle(point, 3, vertexPaint);
    }
    if (points.length >= 2) {
      final path = Path()..moveTo(points.first.dx, points.first.dy);
      for (var i = 1; i < points.length; i++) {
        path.lineTo(points[i].dx, points[i].dy);
      }
      if (kind == 'polygon') {
        path.close();
        canvas.drawPath(
          path,
          Paint()..color = _drawColor.withValues(alpha: 0.12),
        );
      }
      canvas.drawPath(
        path,
        Paint()
          ..color = _drawColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2.5
          ..strokeCap = StrokeCap.round
          ..strokeJoin = StrokeJoin.round,
      );
    }
  }

  void _paintEditableVertices(Canvas canvas) {
    if (editableKind == null || editablePoints.isEmpty) {
      return;
    }
    final stroke = Paint()
      ..color = _drawColor
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.5
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;

    // 编辑中的几何轮廓
    final effectivePoints = <LatLng>[
      for (var i = 0; i < editablePoints.length; i++)
        (i == dragVertexIndex && dragPoint != null)
            ? dragPoint!
            : editablePoints[i],
    ];
    if (effectivePoints.length >= 2) {
      final path = Path()
        ..moveTo(
          projection.project(effectivePoints.first).dx,
          projection.project(effectivePoints.first).dy,
        );
      for (var i = 1; i < effectivePoints.length; i++) {
        final offset = projection.project(effectivePoints[i]);
        path.lineTo(offset.dx, offset.dy);
      }
      if (editableKind == 'polygon') {
        path.close();
      }
      canvas.drawPath(path, stroke);
    }

    for (var i = 0; i < editablePoints.length; i++) {
      final latLng = (i == dragVertexIndex && dragPoint != null)
          ? dragPoint!
          : editablePoints[i];
      final center = projection.project(latLng);
      final rect = Rect.fromCenter(
        center: center,
        width: 12,
        height: 12,
      );
      canvas.drawRect(rect, Paint()..color = Colors.white);
      canvas.drawRect(
        rect,
        Paint()
          ..color = _drawColor
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2,
      );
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
        oldDelegate.drawKind != drawKind ||
        oldDelegate.draftPoints != draftPoints ||
        oldDelegate.editableKind != editableKind ||
        oldDelegate.editablePoints != editablePoints ||
        oldDelegate.dragVertexIndex != dragVertexIndex ||
        oldDelegate.dragPoint != dragPoint ||
        oldDelegate.scheme != scheme ||
        oldDelegate.projection != projection;
  }
}
