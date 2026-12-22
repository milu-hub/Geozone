import 'package:flutter/foundation.dart';

import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/models/map_object.dart';

/// 室外地图编辑模式。
enum MapEditMode { browse, drawPoint, drawLine, drawPolygon, edit }

/// 顶点/几何编辑动作：撤销=PATCH 旧几何，恢复=PATCH 新几何（执行时用最新对象版本）。
class VertexEditAction {
  const VertexEditAction({
    required this.objectId,
    required this.oldGeometry,
    required this.newGeometry,
  });

  final String objectId;
  final Map<String, dynamic> oldGeometry;
  final Map<String, dynamic> newGeometry;
}

/// 室外编辑器状态机：浏览 / 绘制（点线面）/ 顶点编辑 + 撤销恢复栈。
/// 仅管理交互状态与几何构建；持久化（create/update/delete）由调用方执行。
class MapEditController extends ChangeNotifier {
  MapEditMode _mode = MapEditMode.browse;
  String? _drawObjectTypeId;
  List<LatLng> _draft = <LatLng>[];
  MapObject? _editingObject;
  List<LatLng> _editablePoints = <LatLng>[];
  String _editableKind = 'point';

  final List<VertexEditAction> _undo = <VertexEditAction>[];
  final List<VertexEditAction> _redo = <VertexEditAction>[];

  MapEditMode get mode => _mode;
  String? get drawObjectTypeId => _drawObjectTypeId;
  List<LatLng> get draft => List<LatLng>.unmodifiable(_draft);
  MapObject? get editingObject => _editingObject;
  List<LatLng> get editablePoints => List<LatLng>.unmodifiable(_editablePoints);
  String get editableKind => _editableKind;
  bool get canUndo => _undo.isNotEmpty;
  bool get canRedo => _redo.isNotEmpty;

  bool get isDrawMode =>
      _mode == MapEditMode.drawPoint ||
      _mode == MapEditMode.drawLine ||
      _mode == MapEditMode.drawPolygon;

  int get minDraftPoints => switch (_mode) {
    MapEditMode.drawPoint => 1,
    MapEditMode.drawLine => 2,
    MapEditMode.drawPolygon => 3,
    _ => 1,
  };

  bool get canFinishDraw =>
      isDrawMode && _drawObjectTypeId != null && _draft.length >= minDraftPoints;

  void reset() {
    _mode = MapEditMode.browse;
    _drawObjectTypeId = null;
    _draft = <LatLng>[];
    _editingObject = null;
    _editablePoints = <LatLng>[];
    _editableKind = 'point';
    notifyListeners();
  }

  void setMode(MapEditMode mode) {
    _mode = mode;
    _drawObjectTypeId = null;
    _draft = <LatLng>[];
    _editingObject = null;
    _editablePoints = <LatLng>[];
    _editableKind = 'point';
    notifyListeners();
  }

  void beginDraw(String kind, String objectTypeId) {
    _mode = switch (kind) {
      'point' => MapEditMode.drawPoint,
      'line' => MapEditMode.drawLine,
      _ => MapEditMode.drawPolygon,
    };
    _drawObjectTypeId = objectTypeId;
    _draft = <LatLng>[];
    _editingObject = null;
    _editablePoints = <LatLng>[];
    notifyListeners();
  }

  void addDraftPoint(LatLng point) {
    _draft = <LatLng>[..._draft, point];
    notifyListeners();
  }

  void undoDraftPoint() {
    if (_draft.isEmpty) {
      return;
    }
    _draft = _draft.sublist(0, _draft.length - 1);
    notifyListeners();
  }

  void clearDraft() {
    _draft = <LatLng>[];
    notifyListeners();
  }

  /// 由草稿构建 GeoJSON 几何（点/线/闭合面），未达点数返回 null。
  Map<String, dynamic>? buildGeometry() {
    if (!canFinishDraw || _draft.isEmpty) {
      return null;
    }
    switch (_mode) {
      case MapEditMode.drawPoint:
        return <String, dynamic>{
          'type': 'Point',
          'coordinates': [_draft.first.lng, _draft.first.lat],
        };
      case MapEditMode.drawLine:
        return <String, dynamic>{
          'type': 'LineString',
          'coordinates': [
            for (final point in _draft) [point.lng, point.lat],
          ],
        };
      case MapEditMode.drawPolygon:
        return <String, dynamic>{
          'type': 'Polygon',
          'coordinates': [
            [
              for (final point in _draft) [point.lng, point.lat],
              [_draft.first.lng, _draft.first.lat],
            ],
          ],
        };
      case MapEditMode.browse:
      case MapEditMode.edit:
        return null;
    }
  }

  /// 进入顶点编辑；仅支持单 Point/LineString/单外环 Polygon，返回是否成功。
  bool startEditing(MapObject object) {
    final kind = object.geometry?['type'];
    final points = _editablePointsFor(object);
    if (kind == null || points == null) {
      return false;
    }
    _mode = MapEditMode.edit;
    _editingObject = object;
    _editablePoints = points;
    _editableKind = kind;
    _draft = <LatLng>[];
    _drawObjectTypeId = null;
    notifyListeners();
    return true;
  }

  void stopEditing() {
    _mode = MapEditMode.browse;
    _editingObject = null;
    _editablePoints = <LatLng>[];
    _editableKind = 'point';
    notifyListeners();
  }

  void moveVertex(int index, LatLng point) {
    if (index < 0 || index >= _editablePoints.length) {
      return;
    }
    _editablePoints[index] = point;
    notifyListeners();
  }

  Map<String, dynamic>? buildEditedGeometry() {
    if (_editablePoints.isEmpty) {
      return null;
    }
    switch (_editableKind) {
      case 'Point':
        return <String, dynamic>{
          'type': 'Point',
          'coordinates': [_editablePoints.first.lng, _editablePoints.first.lat],
        };
      case 'LineString':
        return <String, dynamic>{
          'type': 'LineString',
          'coordinates': [
            for (final point in _editablePoints) [point.lng, point.lat],
          ],
        };
      case 'Polygon':
        return <String, dynamic>{
          'type': 'Polygon',
          'coordinates': [
            [
              for (final point in _editablePoints) [point.lng, point.lat],
              [_editablePoints.first.lng, _editablePoints.first.lat],
            ],
          ],
        };
      default:
        return null;
    }
  }

  void record(VertexEditAction action) {
    _undo.add(action);
    _redo.clear();
    notifyListeners();
  }

  VertexEditAction? popUndo() {
    if (_undo.isEmpty) {
      return null;
    }
    final action = _undo.removeLast();
    _redo.add(action);
    notifyListeners();
    return action;
  }

  VertexEditAction? popRedo() {
    if (_redo.isEmpty) {
      return null;
    }
    final action = _redo.removeLast();
    _undo.add(action);
    notifyListeners();
    return action;
  }

  static List<LatLng>? _editablePointsFor(MapObject object) {
    final geometry = object.geometry;
    if (geometry == null) {
      return null;
    }
    final coordinates = geometry['coordinates'];
    switch (geometry['type']) {
      case 'Point':
        final point = positionToLatLng(coordinates);
        return point == null ? null : <LatLng>[point];
      case 'LineString':
        if (coordinates is! List) {
          return null;
        }
        final points = <LatLng>[
          for (final item in coordinates) ?positionToLatLng(item),
        ];
        return points.length >= 2 ? points : null;
      case 'Polygon':
        if (coordinates is! List || coordinates.isEmpty) {
          return null;
        }
        final ring = coordinates.first;
        if (ring is! List) {
          return null;
        }
        final points = <LatLng>[
          for (final item in ring) ?positionToLatLng(item),
        ];
        if (points.isNotEmpty && points.first == points.last) {
          points.removeLast();
        }
        return points.length >= 3 ? points : null;
      default:
        return null;
    }
  }
}
