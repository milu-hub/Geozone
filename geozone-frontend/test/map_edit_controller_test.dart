import 'package:flutter_test/flutter_test.dart';

import 'package:geozone_frontend/core/geo_utils.dart';

import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/state/map_edit_controller.dart';

MapObject _object(String id, Map<String, dynamic> geometry, {int version = 1}) {
  return MapObject.fromJson(<String, dynamic>{
    'id': id,
    'project_id': 'p1',
    'object_type_id': 't1',
    'layer_id': null,
    'region_id': null,
    'parent_id': null,
    'name': '对象',
    'description': '',
    'geometry': geometry,
    'local_geometry': null,
    'floor_id': null,
    'tags': <Object>[],
    'style': <String, Object>{},
    'custom_attributes': <String, Object>{},
    'visibility': 'private',
    'status': 'draft',
    'version': version,
    'owner_id': 'u1',
    'created_at': '2026-12-01T00:00:00Z',
    'updated_at': '2026-12-01T00:00:00Z',
    'professional': null,
  });
}

void main() {
  test('绘制：点/线/面草稿构建几何', () {
    final controller = MapEditController();
    addTearDown(controller.dispose);

    controller.beginDraw('polygon', 't1');
    expect(controller.canFinishDraw, isFalse);
    controller.addDraftPoint(const LatLng(30.0, 120.0));
    controller.addDraftPoint(const LatLng(30.01, 120.0));
    controller.addDraftPoint(const LatLng(30.01, 120.01));
    expect(controller.minDraftPoints, 3);
    expect(controller.canFinishDraw, isTrue);
    final polygon = controller.buildGeometry();
    expect(polygon!['type'], 'Polygon');
    final ring = (polygon['coordinates'] as List).first as List;
    expect(ring.length, 4);
    expect(ring.first, ring.last);

    controller.beginDraw('line', 't2');
    controller.addDraftPoint(const LatLng(30.0, 120.0));
    controller.addDraftPoint(const LatLng(30.0, 120.01));
    expect(controller.buildGeometry()!['type'], 'LineString');

    controller.beginDraw('point', 't2');
    controller.addDraftPoint(const LatLng(30.0, 120.0));
    final point = controller.buildGeometry();
    expect(point!['type'], 'Point');
    expect((point['coordinates'] as List).length, 2);
  });

  test('编辑：点/线/面顶点解析、移动与几何重建', () {
    final controller = MapEditController();
    addTearDown(controller.dispose);

    final polygon = _object(
      'o1',
      <String, dynamic>{
        'type': 'Polygon',
        'coordinates': [
          [
            [120.0, 30.0],
            [120.01, 30.0],
            [120.01, 30.01],
            [120.0, 30.01],
            [120.0, 30.0],
          ],
        ],
      },
    );
    expect(controller.startEditing(polygon), isTrue);
    expect(controller.editableKind, 'Polygon');
    expect(controller.editablePoints.length, 4);
    controller.moveVertex(0, const LatLng(30.02, 120.02));
    final edited = controller.buildEditedGeometry();
    expect(edited!['type'], 'Polygon');
    final ring = (edited['coordinates'] as List).first as List;
    expect(ring.first, [120.02, 30.02]);

    final point = _object(
      'o2',
      <String, dynamic>{
        'type': 'Point',
        'coordinates': [120.0, 30.0],
      },
    );
    expect(controller.startEditing(point), isTrue);
    expect(controller.editablePoints.length, 1);
    expect(controller.buildEditedGeometry()!['type'], 'Point');

    final line = _object(
      'o3',
      <String, dynamic>{
        'type': 'LineString',
        'coordinates': [
          [120.0, 30.0],
          [120.01, 30.0],
        ],
      },
    );
    expect(controller.startEditing(line), isTrue);
    expect(controller.editablePoints.length, 2);
    expect(controller.buildEditedGeometry()!['type'], 'LineString');

    final multi = _object(
      'o4',
      <String, dynamic>{
        'type': 'MultiPolygon',
        'coordinates': [
          [
            [
              [120.0, 30.0],
              [120.01, 30.0],
              [120.0, 30.01],
              [120.0, 30.0],
            ],
          ],
        ],
      },
    );
    expect(controller.startEditing(multi), isFalse);
  });

  test('撤销/恢复栈：记录、弹出顺序', () {
    final controller = MapEditController();
    addTearDown(controller.dispose);

    expect(controller.canUndo, isFalse);
    expect(controller.canRedo, isFalse);

    final first = VertexEditAction(
      objectId: 'o1',
      oldGeometry: const <String, dynamic>{'type': 'Point', 'coordinates': [1, 1]},
      newGeometry: const <String, dynamic>{'type': 'Point', 'coordinates': [2, 2]},
    );
    final second = VertexEditAction(
      objectId: 'o1',
      oldGeometry: const <String, dynamic>{'type': 'Point', 'coordinates': [2, 2]},
      newGeometry: const <String, dynamic>{'type': 'Point', 'coordinates': [3, 3]},
    );
    controller.record(first);
    controller.record(second);
    expect(controller.canUndo, isTrue);
    expect(controller.canRedo, isFalse);

    expect(controller.popUndo(), same(second));
    expect(controller.canRedo, isTrue);
    expect(controller.popRedo(), same(second));
    expect(controller.canRedo, isFalse);
    expect(controller.popUndo(), same(second));
    expect(controller.popUndo(), same(first));
    expect(controller.canUndo, isFalse);
  });
}
