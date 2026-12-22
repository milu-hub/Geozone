import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/gestures.dart' show PointerScrollEvent;
import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/core/geo_utils.dart'
    show distanceToRings, pointInPolygon;
import 'package:geozone_frontend/core/local_projection.dart';
import 'package:geozone_frontend/models/indoor.dart';
import 'package:geozone_frontend/models/map_object.dart';

enum IndoorCanvasTool {
  select,
  drawSpace,
  placeDoor,
  connectSpace,
  drawCustomPoint,
  drawCustomLine,
  drawCustomArea,
}

/// 室内二维画布（楼层本地米制坐标）：网格/比例尺、空间/门/连接/连接器、草稿绘制、
/// 选中命中、顶点拖拽；支持拖拽平移与滚轮/双指缩放。
class IndoorCanvas extends StatefulWidget {
  const IndoorCanvas({
    super.key,
    required this.floor,
    required this.spaces,
    required this.doors,
    required this.connections,
    required this.connectors,
    this.baseMapPlacement,
    this.baseMapImage,
    this.customObjects = const <MapObject>[],
    this.selectedCustomId,
    this.onSelectCustom,
    required this.tool,
    this.selectedSpaceId,
    this.selectedDoorId,
    this.selectedConnectorId,
    this.editableRing,
    this.draft = const <LocalPoint>[],
    this.onSelectSpace,
    this.onSelectDoor,
    this.onSelectConnector,
    this.onCanvasTap,
    this.onRingEdited,
    this.onCursorChanged,
  });

  final FloorInfo? floor;
  final List<MapObject> spaces;
  final List<MapObject> doors;
  final List<ConnectionInfo> connections;
  final List<ConnectorInfo> connectors;
  final BaseMapPlacement? baseMapPlacement;
  final ui.Image? baseMapImage;
  final List<MapObject> customObjects;
  final String? selectedCustomId;
  final ValueChanged<MapObject?>? onSelectCustom;
  final IndoorCanvasTool tool;
  final String? selectedSpaceId;
  final String? selectedDoorId;
  final String? selectedConnectorId;
  final List<LocalPoint>? editableRing;
  final List<LocalPoint> draft;
  final ValueChanged<MapObject?>? onSelectSpace;
  final ValueChanged<MapObject?>? onSelectDoor;
  final ValueChanged<ConnectorInfo?>? onSelectConnector;
  final ValueChanged<LocalPoint>? onCanvasTap;
  final ValueChanged<List<LocalPoint>>? onRingEdited;
  final ValueChanged<LocalPoint?>? onCursorChanged;

  @override
  State<IndoorCanvas> createState() => _IndoorCanvasState();
}

class _IndoorCanvasState extends State<IndoorCanvas> {
  double _zoom = 1.0;
  Offset _pan = Offset.zero;

  double _gestureStartZoom = 1.0;
  Offset? _gestureStartWorldFocal;
  Offset? _pointerDownPosition;
  int? _dragVertexIndex;
  List<LocalPoint>? _draggingRing;
  LocalPoint? _cursor;

  @override
  void didUpdateWidget(covariant IndoorCanvas oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.floor?.id != widget.floor?.id) {
      _zoom = 1.0;
      _pan = Offset.zero;
      _dragVertexIndex = null;
      _draggingRing = null;
      _cursor = null;
    }
  }

  Offset _toScreen(Offset baseCanvas, double zoom, Offset pan) {
    return baseCanvas * zoom + pan;
  }

  LocalPoint _toLocal(Offset screen, LocalProjection projection) {
    return projection.toLocal((screen - _pan) / _zoom);
  }

  Offset _localToScreen(LocalPoint point, LocalProjection projection) {
    return _toScreen(projection.toCanvas(point), _zoom, _pan);
  }

  List<LocalPoint> _contentPoints() {
    final points = <LocalPoint>[];
    final placement = widget.baseMapPlacement;
    if (placement != null) {
      points.addAll(placement.corners());
    }
    for (final object in widget.customObjects) {
      points.addAll(localPointsFromGeometry(object.localGeometry));
    }
    for (final space in widget.spaces) {
      points.addAll(localPointsFromGeometry(space.localGeometry));
    }
    for (final door in widget.doors) {
      final point = localPointFromGeometry(door.localGeometry);
      if (point != null) {
        points.add(point);
      }
    }
    for (final connector in widget.connectors) {
      final floor = widget.floor;
      if (floor == null) {
        continue;
      }
      final position = connector.positionAtLevel(floor.levelIndex);
      if (position != null) {
        points.add(LocalPoint(position.x, position.y));
      }
    }
    points.addAll(widget.draft);
    if (widget.editableRing != null) {
      points.addAll(_draggingRing ?? widget.editableRing!);
    }
    return points;
  }

  LocalProjection _buildProjection(Size size) {
    final floor = widget.floor;
    return LocalProjection.fit(
      points: _contentPoints(),
      size: size,
      planeWidthM: floor?.planeWidthM,
      planeHeightM: floor?.planeHeightM,
      padding: 40,
    );
  }

  MapObject? _hitSpace(
    Offset screen,
    LocalProjection projection,
  ) {
    for (final space in widget.spaces.reversed) {
      final polygons = localPolygonsFromGeometry(space.localGeometry);
      for (final rings in polygons) {
        final screenRings = rings
            .map(
              (ring) => ring
                  .map((point) => _localToScreen(point, projection))
                  .toList(),
            )
            .toList();
        if (pointInPolygon(screen, screenRings) ||
            distanceToRings(screen, screenRings) <= 8) {
          return space;
        }
      }
    }
    return null;
  }

  MapObject? _hitDoor(Offset screen, LocalProjection projection) {
    for (final door in widget.doors.reversed) {
      final point = localPointFromGeometry(door.localGeometry);
      if (point == null) {
        continue;
      }
      if ((_localToScreen(point, projection) - screen).distance <= 14) {
        return door;
      }
    }
    return null;
  }

  MapObject? _hitCustom(Offset screen, LocalProjection projection) {
    for (final object in widget.customObjects.reversed) {
      final geometry = object.localGeometry;
      if (geometry == null) {
        continue;
      }
      final type = geometry['type'];
      if (type == 'Point') {
        final point = localPointFromGeometry(geometry);
        if (point != null &&
            (_localToScreen(point, projection) - screen).distance <= 14) {
          return object;
        }
        continue;
      }
      if (type == 'LineString' || type == 'MultiLineString') {
        final points = localPointsFromGeometry(geometry).toList();
        if (_distanceToPolyline(screen, points, projection) <= 10) {
          return object;
        }
        continue;
      }
      final polygons = localPolygonsFromGeometry(geometry);
      for (final rings in polygons) {
        final screenRings = rings
            .map(
              (ring) => ring
                  .map((point) => _localToScreen(point, projection))
                  .toList(),
            )
            .toList();
        if (pointInPolygon(screen, screenRings) ||
            distanceToRings(screen, screenRings) <= 8) {
          return object;
        }
      }
    }
    return null;
  }

  double _distanceToPolyline(
    Offset screen,
    List<LocalPoint> points,
    LocalProjection projection,
  ) {
    var best = double.infinity;
    for (var i = 0; i + 1 < points.length; i++) {
      final a = _localToScreen(points[i], projection);
      final b = _localToScreen(points[i + 1], projection);
      best = math.min(best, _distanceToSegment(screen, a, b));
    }
    if (points.isNotEmpty) {
      best = math.min(
        best,
        (_localToScreen(points.first, projection) - screen).distance,
      );
    }
    return best;
  }

  double _distanceToSegment(Offset point, Offset a, Offset b) {
    final ab = b - a;
    final lengthSq = ab.dx * ab.dx + ab.dy * ab.dy;
    if (lengthSq == 0) {
      return (point - a).distance;
    }
    var t = ((point.dx - a.dx) * ab.dx + (point.dy - a.dy) * ab.dy) / lengthSq;
    t = t.clamp(0.0, 1.0);
    final proj = Offset(a.dx + ab.dx * t, a.dy + ab.dy * t);
    return (point - proj).distance;
  }

  ConnectorInfo? _hitConnector(Offset screen, LocalProjection projection) {
    final floor = widget.floor;
    if (floor == null) {
      return null;
    }
    for (final connector in widget.connectors.reversed) {
      final position = connector.positionAtLevel(floor.levelIndex);
      if (position == null) {
        continue;
      }
      final point = LocalPoint(position.x, position.y);
      if ((_localToScreen(point, projection) - screen).distance <= 14) {
        return connector;
      }
    }
    return null;
  }

  void _handleTap(Offset screen, LocalProjection projection) {
    if (widget.tool == IndoorCanvasTool.drawSpace ||
        widget.tool == IndoorCanvasTool.placeDoor ||
        widget.tool == IndoorCanvasTool.drawCustomPoint ||
        widget.tool == IndoorCanvasTool.drawCustomLine ||
        widget.tool == IndoorCanvasTool.drawCustomArea) {
      widget.onCanvasTap?.call(_toLocal(screen, projection));
      return;
    }
    final door = _hitDoor(screen, projection);
    if (door != null) {
      widget.onSelectDoor?.call(door);
      return;
    }
    final connector = _hitConnector(screen, projection);
    if (connector != null) {
      widget.onSelectConnector?.call(connector);
      return;
    }
    final custom = _hitCustom(screen, projection);
    if (custom != null) {
      widget.onSelectCustom?.call(custom);
      return;
    }
    final space = _hitSpace(screen, projection);
    widget.onSelectSpace?.call(space);
  }

  int? _hitVertex(Offset screen, LocalProjection projection) {
    final ring = widget.editableRing;
    if (ring == null || ring.isEmpty) {
      return null;
    }
    var bestIndex = -1;
    var bestDistance = 16.0;
    for (var i = 0; i < ring.length; i++) {
      final distance = (_localToScreen(ring[i], projection) - screen).distance;
      if (distance <= bestDistance) {
        bestDistance = distance;
        bestIndex = i;
      }
    }
    return bestIndex >= 0 ? bestIndex : null;
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return LayoutBuilder(
      builder: (context, constraints) {
        final size = Size(constraints.maxWidth, constraints.maxHeight);
        final projection = _buildProjection(size);
        final previewRing =
            _draggingRing ?? widget.editableRing;
        return ClipRect(
          child: Listener(
            onPointerDown: (event) {
              _pointerDownPosition = event.localPosition;
            },
            onPointerUp: (_) => _pointerDownPosition = null,
            onPointerCancel: (_) => _pointerDownPosition = null,
            onPointerSignal: (event) {
              if (event is PointerScrollEvent) {
                final factor = event.scrollDelta.dy > 0 ? 0.9 : 1.1;
                final nextZoom = (_zoom * factor).clamp(0.25, 25.0);
                final worldBefore =
                    (event.localPosition - _pan) / _zoom;
                setState(() {
                  _pan = event.localPosition - worldBefore * nextZoom;
                  _zoom = nextZoom;
                });
              }
            },
            child: MouseRegion(
              onHover: (event) {
                if (widget.tool != IndoorCanvasTool.drawSpace) {
                  return;
                }
                final local = _toLocal(event.localPosition, projection);
                if (_cursor != local) {
                  setState(() => _cursor = local);
                }
              },
              onExit: (_) {
                if (_cursor != null) {
                  setState(() => _cursor = null);
                }
              },
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTapUp: (details) {
                  _handleTap(details.localPosition, projection);
                },
                onScaleStart: (details) {
                  if (widget.tool == IndoorCanvasTool.select &&
                      widget.editableRing != null) {
                    final vertex = _hitVertex(
                      _pointerDownPosition ?? details.localFocalPoint,
                      projection,
                    );
                    if (vertex != null) {
                      setState(() {
                        _dragVertexIndex = vertex;
                        _draggingRing = List<LocalPoint>.of(
                          widget.editableRing!,
                        );
                      });
                      return;
                    }
                  }
                  _gestureStartZoom = _zoom;
                  _gestureStartWorldFocal =
                      (details.localFocalPoint - _pan) / _zoom;
                  _dragVertexIndex = null;
                },
                onScaleUpdate: (details) {
                  final vertex = _dragVertexIndex;
                  final ring = _draggingRing;
                  if (vertex != null && ring != null) {
                    final local = _toLocal(
                      details.localFocalPoint,
                      projection,
                    );
                    final nextRing = List<LocalPoint>.of(ring);
                    nextRing[vertex] = local;
                    setState(() => _draggingRing = nextRing);
                    return;
                  }
                  final nextZoom = (_gestureStartZoom * details.scale).clamp(
                    0.25,
                    25.0,
                  );
                  final world = _gestureStartWorldFocal;
                  if (world == null) {
                    return;
                  }
                  final nextPan = details.localFocalPoint - world * nextZoom;
                  if (nextZoom != _zoom || nextPan != _pan) {
                    setState(() {
                      _zoom = nextZoom;
                      _pan = nextPan;
                    });
                  }
                },
                onScaleEnd: (_) {
                  final ring = _draggingRing;
                  if (_dragVertexIndex != null && ring != null) {
                    _dragVertexIndex = null;
                    _draggingRing = null;
                    widget.onRingEdited?.call(ring);
                    return;
                  }
                  _dragVertexIndex = null;
                  _draggingRing = null;
                },
                child: CustomPaint(
                  size: size,
                  painter: _IndoorPainter(
                    projection: projection,
                    zoom: _zoom,
                    pan: _pan,
                    floor: widget.floor,
                    spaces: widget.spaces,
                    doors: widget.doors,
                    connections: widget.connections,
                    connectors: widget.connectors,
                    baseMapPlacement: widget.baseMapPlacement,
                    baseMapImage: widget.baseMapImage,
                    customObjects: widget.customObjects,
                    selectedCustomId: widget.selectedCustomId,
                    selectedSpaceId: widget.selectedSpaceId,
                    selectedDoorId: widget.selectedDoorId,
                    selectedConnectorId: widget.selectedConnectorId,
                    draft: widget.draft,
                    cursor: _cursor,
                    previewRing: previewRing,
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

class _IndoorPainter extends CustomPainter {
  _IndoorPainter({
    required this.projection,
    required this.zoom,
    required this.pan,
    required this.floor,
    required this.spaces,
    required this.doors,
    required this.connections,
    required this.connectors,
    required this.baseMapPlacement,
    required this.baseMapImage,
    required this.customObjects,
    required this.selectedCustomId,
    required this.selectedSpaceId,
    required this.selectedDoorId,
    required this.selectedConnectorId,
    required this.draft,
    required this.cursor,
    required this.previewRing,
    required this.scheme,
    required this.textDirection,
  });

  final LocalProjection projection;
  final double zoom;
  final Offset pan;
  final FloorInfo? floor;
  final List<MapObject> spaces;
  final List<MapObject> doors;
  final List<ConnectionInfo> connections;
  final List<ConnectorInfo> connectors;
  final BaseMapPlacement? baseMapPlacement;
  final ui.Image? baseMapImage;
  final List<MapObject> customObjects;
  final String? selectedCustomId;
  final String? selectedSpaceId;
  final String? selectedDoorId;
  final String? selectedConnectorId;
  final List<LocalPoint> draft;
  final LocalPoint? cursor;
  final List<LocalPoint>? previewRing;
  final ColorScheme scheme;
  final TextDirection textDirection;

  static const Color _selectedColor = Color(0xFFFF8F00);
  static const Color _doorColor = Color(0xFF1565C0);
  static const Color _entranceColor = Color(0xFFEF6C00);
  static const Color _connectorColor = Color(0xFF6A1B9A);
  static const Color _openColor = Color(0xFF2E7D32);
  static const Color _closedColor = Color(0xFF757575);

  Offset _screen(LocalPoint point) {
    return projection.toCanvas(point) * zoom + pan;
  }

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawRect(
      Offset.zero & size,
      Paint()..color = scheme.surfaceContainerLowest,
    );
    final pixelsPerMeter = projection.scale * zoom;
    _paintBaseMap(canvas);
    _paintGrid(canvas, size, pixelsPerMeter);
    _paintPlaneBorder(canvas);
    _paintConnections(canvas);
    _paintSpaces(canvas);
    _paintCustomObjects(canvas);
    _paintDoors(canvas);
    _paintConnectors(canvas);
    _paintPreviewRing(canvas);
    _paintDraft(canvas);
    _paintScaleBar(canvas, size, pixelsPerMeter);
  }

  void _paintBaseMap(Canvas canvas) {
    final placement = baseMapPlacement;
    if (placement == null) {
      return;
    }
    final centerScreen = _screen(
      LocalPoint(placement.centerX, placement.centerY),
    );
    final widthPx = placement.widthM * projection.scale * zoom;
    final heightPx = placement.heightM * projection.scale * zoom;
    canvas.save();
    canvas.translate(centerScreen.dx, centerScreen.dy);
    // 本地逆时针度数 → 屏幕 y 轴向下，取负角。
    canvas.rotate(-placement.rotationDeg * math.pi / 180.0);
    final rect = Rect.fromCenter(
      center: Offset.zero,
      width: widthPx,
      height: heightPx,
    );
    final image = baseMapImage;
    if (image != null) {
      canvas.drawImageRect(
        image,
        Rect.fromLTWH(0, 0, image.width.toDouble(), image.height.toDouble()),
        rect,
        Paint()
          ..filterQuality = FilterQuality.medium
          ..color = const Color(0xE6FFFFFF),
      );
    } else {
      canvas.drawRect(
        rect,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.4
          ..color = scheme.outline.withValues(alpha: 0.7),
      );
    }
    canvas.restore();
  }

  void _paintGrid(Canvas canvas, Size size, double pixelsPerMeter) {
    final step = niceGridStepMeters(pixelsPerMeter);
    final topLeft = projection.toLocal((Offset.zero - pan) / zoom);
    final bottomRight = projection.toLocal(
      (Offset(size.width, size.height) - pan) / zoom,
    );
    final minX = topLeft.x;
    final maxX = bottomRight.x;
    final minY = bottomRight.y;
    final maxY = topLeft.y;
    final paint = Paint()
      ..color = scheme.outlineVariant.withValues(alpha: 0.4)
      ..strokeWidth = 1;
    final startX = (minX / step).floor() * step;
    var x = startX;
    var guard = 0;
    while (x <= maxX && guard < 400) {
      final screenX = _screen(LocalPoint(x, minY)).dx;
      canvas.drawLine(
        Offset(screenX, 0),
        Offset(screenX, size.height),
        paint,
      );
      guard++;
      x += step;
    }
    final startY = (minY / step).floor() * step;
    var y = startY;
    guard = 0;
    while (y <= maxY && guard < 400) {
      final screenY = _screen(LocalPoint(minX, y)).dy;
      canvas.drawLine(
        Offset(0, screenY),
        Offset(size.width, screenY),
        paint,
      );
      guard++;
      y += step;
    }
    // 原点标记
    final origin = _screen(const LocalPoint(0, 0));
    if (origin.dx >= 0 &&
        origin.dx <= size.width &&
        origin.dy >= 0 &&
        origin.dy <= size.height) {
      canvas.drawCircle(origin, 3, Paint()..color = scheme.outline);
      _paintLabel(
        canvas,
        'O (0,0)',
        origin.translate(18, 10),
        textColor: scheme.outline,
        background: scheme.surface.withValues(alpha: 0.8),
        fontSize: 9,
      );
    }
  }

  void _paintPlaneBorder(Canvas canvas) {
    final currentFloor = floor;
    if (currentFloor == null ||
        currentFloor.planeWidthM == null ||
        currentFloor.planeHeightM == null) {
      return;
    }
    final width = currentFloor.planeWidthM!;
    final height = currentFloor.planeHeightM!;
    final corners = <Offset>[
      _screen(const LocalPoint(0, 0)),
      _screen(LocalPoint(width, 0)),
      _screen(LocalPoint(width, height)),
      _screen(LocalPoint(0, height)),
    ];
    final path = Path()..addPolygon(corners, true);
    canvas.drawPath(
      path,
      Paint()
        ..color = scheme.outline.withValues(alpha: 0.6)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.4,
    );
  }

  List<Offset> _screenRing(List<LocalPoint> ring) {
    return ring.map(_screen).toList();
  }

  Path _ringsPath(List<List<Offset>> rings) {
    final path = Path()..fillType = PathFillType.evenOdd;
    for (final ring in rings) {
      if (ring.length < 2) {
        continue;
      }
      path.moveTo(ring.first.dx, ring.first.dy);
      for (var i = 1; i < ring.length; i++) {
        path.lineTo(ring[i].dx, ring[i].dy);
      }
      path.close();
    }
    return path;
  }

  Color _spaceColor(String? spaceType) {
    switch (spaceType) {
      case 'corridor':
        return const Color(0xFF1565C0);
      case 'shop':
        return const Color(0xFFEF6C00);
      case 'public_area':
        return const Color(0xFF6A1B9A);
      case 'office':
        return const Color(0xFF00838F);
      case 'storage':
        return const Color(0xFF5D4037);
      case 'room':
      default:
        return const Color(0xFF2E7D32);
    }
  }

  void _paintConnections(Canvas canvas) {
    final spaceById = <String, MapObject>{
      for (final space in spaces) space.id: space,
    };
    for (final connection in connections) {
      final a = spaceById[connection.spaceAId];
      final b = spaceById[connection.spaceBId];
      final anchorA = a == null
          ? null
          : localGeometryAnchor(a.localGeometry);
      final anchorB = b == null
          ? null
          : localGeometryAnchor(b.localGeometry);
      if (anchorA == null || anchorB == null) {
        continue;
      }
      final start = _screen(anchorA);
      final end = _screen(anchorB);
      final color = connection.isOpen ? _openColor : _closedColor;
      final paint = Paint()
        ..color = color
        ..strokeWidth = 3
        ..strokeCap = StrokeCap.round
        ..style = PaintingStyle.stroke;
      if (connection.isOpen) {
        canvas.drawLine(start, end, paint);
      } else {
        _drawDashedLine(canvas, start, end, paint);
      }
      final mid = Offset(
        (start.dx + end.dx) / 2,
        (start.dy + end.dy) / 2,
      );
      canvas.drawCircle(mid, 4, Paint()..color = color);
      canvas.drawCircle(mid, 2, Paint()..color = Colors.white);
    }
  }

  void _paintSpaces(Canvas canvas) {
    final showLabels = spaces.length <= 60;
    for (final space in spaces) {
      final selected = space.id == selectedSpaceId;
      final color = _spaceColor(spaceTypeOf(space));
      final polygons = localPolygonsFromGeometry(space.localGeometry);
      for (final rings in polygons) {
        final screenRings = rings.map(_screenRing).toList();
        final path = _ringsPath(screenRings);
        canvas.drawPath(
          path,
          Paint()..color = color.withValues(alpha: selected ? 0.38 : 0.24),
        );
        canvas.drawPath(
          path,
          Paint()
            ..color = selected ? _selectedColor : color
            ..style = PaintingStyle.stroke
            ..strokeWidth = selected ? 3.5 : 2,
        );
      }
      final anchor = localGeometryAnchor(space.localGeometry);
      if (anchor != null && (showLabels || selected)) {
        _paintLabel(
          canvas,
          space.name,
          _screen(anchor),
          textColor: selected ? const Color(0xFF4E342E) : scheme.onSurface,
          background: selected
              ? const Color(0xFFFFE0B2)
              : scheme.surface.withValues(alpha: 0.88),
          bold: selected,
        );
      }
    }
  }

  static const Color _customColor = Color(0xFFC2185B);

  void _paintCustomObjects(Canvas canvas) {
    final showLabels = customObjects.length <= 60;
    for (final object in customObjects) {
      final selected = object.id == selectedCustomId;
      final color = _customColor;
      final geometry = object.localGeometry;
      if (geometry == null) {
        continue;
      }
      final type = geometry['type'];
      if (type == 'Point') {
        final point = localPointFromGeometry(geometry);
        if (point == null) {
          continue;
        }
        final center = _screen(point);
        final radius = selected ? 8.5 : 6.0;
        canvas.drawCircle(
          center,
          radius + 2,
          Paint()..color = selected ? _selectedColor : Colors.white,
        );
        canvas.drawCircle(center, radius, Paint()..color = color);
        canvas.drawCircle(center, radius * 0.38, Paint()..color = Colors.white);
        if (selected || showLabels) {
          _paintLabel(
            canvas,
            object.name,
            center.translate(0, 18),
            textColor: scheme.onSurface,
            background: scheme.surface.withValues(alpha: 0.85),
            fontSize: 10,
          );
        }
        continue;
      }
      if (type == 'LineString' || type == 'MultiLineString') {
        final points = localPointsFromGeometry(geometry).toList();
        if (points.length < 2) {
          continue;
        }
        final screenPoints = points.map(_screen).toList();
        final path = Path()..moveTo(screenPoints.first.dx, screenPoints.first.dy);
        for (var i = 1; i < screenPoints.length; i++) {
          path.lineTo(screenPoints[i].dx, screenPoints[i].dy);
        }
        canvas.drawPath(
          path,
          Paint()
            ..color = selected ? _selectedColor : color
            ..style = PaintingStyle.stroke
            ..strokeWidth = selected ? 3.5 : 2.5
            ..strokeCap = StrokeCap.round,
        );
        final anchor = localGeometryAnchor(geometry);
        if (anchor != null && (showLabels || selected)) {
          _paintLabel(
            canvas,
            object.name,
            _screen(anchor),
            textColor: scheme.onSurface,
            background: scheme.surface.withValues(alpha: 0.86),
            fontSize: 10,
          );
        }
        continue;
      }
      final polygons = localPolygonsFromGeometry(geometry);
      for (final rings in polygons) {
        final screenRings = rings.map(_screenRing).toList();
        final path = _ringsPath(screenRings);
        canvas.drawPath(
          path,
          Paint()..color = color.withValues(alpha: selected ? 0.3 : 0.14),
        );
        canvas.drawPath(
          path,
          Paint()
            ..color = selected ? _selectedColor : color
            ..style = PaintingStyle.stroke
            ..strokeWidth = selected ? 3.5 : 2,
        );
      }
      final anchor = localGeometryAnchor(geometry);
      if (anchor != null && (showLabels || selected)) {
        _paintLabel(
          canvas,
          object.name,
          _screen(anchor),
          textColor: scheme.onSurface,
          background: scheme.surface.withValues(alpha: 0.86),
          fontSize: 10,
        );
      }
    }
  }

  void _paintDoors(Canvas canvas) {
    for (final door in doors) {
      final point = localPointFromGeometry(door.localGeometry);
      if (point == null) {
        continue;
      }
      final selected = door.id == selectedDoorId;
      final isEntrance = doorIsEntranceOf(door);
      final color = isEntrance ? _entranceColor : _doorColor;
      final center = _screen(point);
      final radius = selected ? 8.5 : 6.5;
      canvas.drawCircle(
        center,
        radius + 2.5,
        Paint()..color = selected ? _selectedColor : Colors.white,
      );
      canvas.drawCircle(center, radius, Paint()..color = color);
      canvas.drawCircle(center, radius * 0.42, Paint()..color = Colors.white);
      if (selected || doors.length <= 30) {
        _paintLabel(
          canvas,
          door.name,
          center.translate(0, 18),
          textColor: scheme.onSurface,
          background: scheme.surface.withValues(alpha: 0.85),
          fontSize: 10,
        );
      }
    }
  }

  void _paintConnectors(Canvas canvas) {
    final currentFloor = floor;
    if (currentFloor == null) {
      return;
    }
    for (final connector in connectors) {
      final position = connector.positionAtLevel(currentFloor.levelIndex);
      if (position == null) {
        continue;
      }
      final selected = connector.id == selectedConnectorId;
      final center = _screen(LocalPoint(position.x, position.y));
      final half = selected ? 9.0 : 7.0;
      final path = Path()
        ..moveTo(center.dx, center.dy - half)
        ..lineTo(center.dx + half, center.dy)
        ..lineTo(center.dx, center.dy + half)
        ..lineTo(center.dx - half, center.dy)
        ..close();
      canvas.drawPath(path, Paint()..color = _connectorColor);
      if (selected) {
        canvas.drawPath(
          path,
          Paint()
            ..color = _selectedColor
            ..style = PaintingStyle.stroke
            ..strokeWidth = 2.5,
        );
      }
      canvas.drawCircle(
        center,
        half * 0.32,
        Paint()..color = Colors.white,
      );
      _paintLabel(
        canvas,
        connector.name,
        center.translate(0, -18),
        textColor: selected ? const Color(0xFF4E342E) : scheme.onSurface,
        background: selected
            ? const Color(0xFFFFE0B2)
            : scheme.surface.withValues(alpha: 0.86),
        fontSize: 10,
        bold: selected,
      );
    }
  }

  void _paintPreviewRing(Canvas canvas) {
    final ring = previewRing;
    if (ring == null || ring.isEmpty) {
      return;
    }
    final screen = _screenRing(ring);
    final path = _ringsPath(<List<Offset>>[screen]);
    canvas.drawPath(
      path,
      Paint()..color = _selectedColor.withValues(alpha: 0.12),
    );
    canvas.drawPath(
      path,
      Paint()
        ..color = _selectedColor
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.5,
    );
    if (selectedSpaceId != null) {
      final handleStroke = Paint()
        ..color = _selectedColor
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2;
      final handleDot = Paint()..color = _selectedColor;
      for (final point in screen) {
        canvas.drawCircle(point, 6, Paint()..color = Colors.white);
        canvas.drawCircle(point, 6, handleStroke);
        canvas.drawCircle(point, 2, handleDot);
      }
    }
  }

  void _paintDraft(Canvas canvas) {
    if (draft.isEmpty) {
      return;
    }
    final points = draft.map(_screen).toList();
    final linePaint = Paint()
      ..color = scheme.primary
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.5
      ..strokeCap = StrokeCap.round
      ..strokeJoin = StrokeJoin.round;
    final path = Path()..moveTo(points.first.dx, points.first.dy);
    for (var i = 1; i < points.length; i++) {
      path.lineTo(points[i].dx, points[i].dy);
    }
    if (cursor != null) {
      final cursorScreen = _screen(cursor!);
      path.lineTo(cursorScreen.dx, cursorScreen.dy);
    }
    if (points.length >= 3) {
      final fillPath = Path()..addPolygon(points, true);
      canvas.drawPath(
        fillPath,
        Paint()..color = scheme.primary.withValues(alpha: 0.14),
      );
      _drawDashedLine(
        canvas,
        points.last,
        points.first,
        Paint()
          ..color = scheme.primary.withValues(alpha: 0.7)
          ..strokeWidth = 1.5
          ..style = PaintingStyle.stroke,
      );
    }
    canvas.drawPath(path, linePaint);
    for (var i = 0; i < points.length; i++) {
      final point = points[i];
      canvas.drawCircle(
        point,
        i == 0 ? 6 : 5,
        Paint()..color = i == 0 ? scheme.primary : Colors.white,
      );
      canvas.drawCircle(
        point,
        i == 0 ? 6 : 5,
        Paint()
          ..color = scheme.primary
          ..style = PaintingStyle.stroke
          ..strokeWidth = 2,
      );
      _paintLabel(
        canvas,
        'P${i + 1}',
        point.translate(0, -15),
        textColor: scheme.primary,
        background: scheme.surface.withValues(alpha: 0.85),
        fontSize: 9,
      );
    }
  }

  void _paintScaleBar(Canvas canvas, Size size, double pixelsPerMeter) {
    final meters = niceGridStepMeters(pixelsPerMeter);
    final barWidth = (meters * pixelsPerMeter).clamp(36.0, 140.0);
    final origin = Offset(16, size.height - 26);
    final end = origin.translate(barWidth, 0);
    canvas.drawLine(
      origin,
      end,
      Paint()
        ..color = scheme.onSurface
        ..strokeWidth = 2,
    );
    canvas.drawLine(
      origin.translate(0, -4),
      origin.translate(0, 4),
      Paint()
        ..color = scheme.onSurface
        ..strokeWidth = 1.5,
    );
    canvas.drawLine(
      end.translate(0, -4),
      end.translate(0, 4),
      Paint()
        ..color = scheme.onSurface
        ..strokeWidth = 1.5,
    );
    final label = meters >= 1
        ? '${meters.toStringAsFixed(meters < 10 ? 1 : 0)} m'
        : '${meters.toStringAsFixed(1)} m';
    _paintLabel(
      canvas,
      label,
      origin.translate(barWidth / 2, 14),
      textColor: scheme.onSurface,
      background: scheme.surface.withValues(alpha: 0.85),
      fontSize: 10,
    );
  }

  void _drawDashedLine(Canvas canvas, Offset start, Offset end, Paint paint) {
    final total = (end - start).distance;
    if (total <= 0) {
      return;
    }
    final direction = (end - start) / total;
    const dash = 7.0;
    const gap = 5.0;
    var distance = 0.0;
    while (distance < total) {
      final segmentEnd = (distance + dash).clamp(0.0, total);
      canvas.drawLine(
        start + direction * distance,
        start + direction * segmentEnd,
        paint,
      );
      distance += dash + gap;
    }
  }

  void _paintLabel(
    Canvas canvas,
    String text,
    Offset center, {
    required Color textColor,
    required Color background,
    double fontSize = 11,
    bool bold = false,
  }) {
    if (text.isEmpty) {
      return;
    }
    final painter = TextPainter(
      text: TextSpan(
        text: text,
        style: TextStyle(
          fontSize: fontSize,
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
  bool shouldRepaint(covariant _IndoorPainter oldDelegate) {
    return oldDelegate.zoom != zoom ||
        oldDelegate.pan != pan ||
        oldDelegate.floor?.id != floor?.id ||
        oldDelegate.spaces != spaces ||
        oldDelegate.doors != doors ||
        oldDelegate.connections != connections ||
        oldDelegate.connectors != connectors ||
        oldDelegate.baseMapPlacement != baseMapPlacement ||
        oldDelegate.baseMapImage != baseMapImage ||
        oldDelegate.customObjects != customObjects ||
        oldDelegate.selectedCustomId != selectedCustomId ||
        oldDelegate.selectedSpaceId != selectedSpaceId ||
        oldDelegate.selectedDoorId != selectedDoorId ||
        oldDelegate.selectedConnectorId != selectedConnectorId ||
        oldDelegate.draft != draft ||
        oldDelegate.cursor != cursor ||
        oldDelegate.previewRing != previewRing ||
        oldDelegate.scheme != scheme ||
        oldDelegate.projection.bounds != projection.bounds ||
        oldDelegate.projection.size != projection.size;
  }
}
