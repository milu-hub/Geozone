import 'package:flutter_test/flutter_test.dart';

import 'package:geozone_frontend/models/favorite.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/navigation.dart';
import 'package:geozone_frontend/models/object_type.dart';
import 'package:geozone_frontend/models/project.dart';
import 'package:geozone_frontend/models/search.dart';
import 'package:geozone_frontend/models/user.dart';
import 'package:geozone_frontend/models/workspace.dart';

void main() {
  test('TokenBundle 与 UserMe 解析', () {
    final bundle = TokenBundle.fromJson({
      'access_token': 'a',
      'token_type': 'Bearer',
      'expires_in': 900,
      'refresh_token': 'r',
      'user': {
        'id': 'u1',
        'username': 'demo',
        'nickname': '演示',
        'avatar_url': null,
      },
    });
    expect(bundle.accessToken, 'a');
    expect(bundle.refreshToken, 'r');
    expect(bundle.expiresIn, 900);
    expect(bundle.user.username, 'demo');

    final me = UserMe.fromJson({
      'id': 'u1',
      'username': 'demo',
      'email': 'demo@example.com',
      'nickname': '演示',
      'created_at': '2026-12-10T08:00:00Z',
    });
    expect(me.email, 'demo@example.com');
    expect(me.createdAt?.isUtc, isTrue);
  });

  test('Workspace / MapProject 权限辅助', () {
    final workspace = Workspace.fromJson({
      'id': 'w1',
      'name': '个人空间',
      'type': 'personal',
      'role': 'owner',
      'member_count': 1,
      'created_at': '2026-12-10T08:00:00Z',
    });
    expect(workspace.isPersonal, isTrue);
    expect(workspace.canEdit, isTrue);
    expect(roleLabel(workspace.role), '所有者');

    final project = MapProject.fromJson({
      'id': 'p1',
      'workspace_id': 'w1',
      'name': '演示村庄',
      'status': 'active',
      'role': 'viewer',
      'object_count': 3,
      'created_at': '2026-12-10T08:00:00Z',
      'updated_at': '2026-12-11T08:00:00Z',
    });
    expect(project.canEdit, isFalse);
    expect(project.objectCount, 3);
  });

  test('MapObject 解析室内/专业属性/默认值', () {
    final outdoor = MapObject.fromJson({
      'id': 'o1',
      'project_id': 'p1',
      'object_type_id': 't1',
      'name': '3 号温室',
      'description': '',
      'geometry': {
        'type': 'Point',
        'coordinates': [120.1, 30.2],
      },
      'tags': ['温室'],
      'custom_attributes': {'crop': '番茄'},
      'visibility': 'public',
      'status': 'published',
      'version': 4,
      'owner_id': 'u1',
      'professional': {
        'road': {'road_class': 'village'},
      },
      'created_at': '2026-12-10T08:00:00Z',
      'updated_at': '2026-12-11T08:00:00Z',
    });
    expect(outdoor.isIndoor, isFalse);
    expect(visibilityLabel(outdoor.visibility), '公开');
    expect(objectStatusLabel(outdoor.status), '已发布');
    expect(outdoor.customAttributes['crop'], '番茄');
    expect(outdoor.professional?['road'], isA<Map>());

    final indoor = MapObject.fromJson({
      'id': 'o2',
      'project_id': 'p1',
      'object_type_id': 't2',
      'name': '会议室',
      'description': null,
      'floor_id': 'f1',
      'local_geometry': {
        'type': 'Polygon',
        'coordinates': [
          [
            [0, 0],
            [4, 0],
            [4, 3],
            [0, 0],
          ],
        ],
      },
      'visibility': 'private',
      'status': 'draft',
      'version': 1,
      'owner_id': 'u1',
      'created_at': '2026-12-10T08:00:00Z',
      'updated_at': '2026-12-10T08:00:00Z',
    });
    expect(indoor.isIndoor, isTrue);
    expect(indoor.geometry, isNull);
    expect(indoor.localGeometry?['type'], 'Polygon');
  });

  test('ObjectType 解析平台与字段定义', () {
    final type = ObjectType.fromJson({
      'id': 't1',
      'project_id': null,
      'code': 'building',
      'name': '建筑',
      'geometry_kind': 'polygon',
      'is_system': true,
      'attributes': [
        {
          'id': 'a1',
          'key': 'height',
          'label': '高度',
          'field_type': 'number',
          'required': false,
          'searchable': false,
          'schema_version': 2,
        },
      ],
    });
    expect(type.isPlatform, isTrue);
    expect(type.attributes.single.label, '高度');
    expect(type.attributes.single.schemaVersion, 2);
  });

  test('SearchContext / FavoriteItem 摘要', () {
    final context = SearchContext.fromJson({
      'project': '我的村庄',
      'region': '东区',
      'building': null,
      'floor': null,
    });
    expect(context.summary, '我的村庄 · 东区');

    final item = FavoriteItem.fromJson({
      'target_type': 'object',
      'target_id': 'o1',
      'created_at': '2026-12-10T08:00:00Z',
      'summary': {'id': 'o1', 'name': '东区农田'},
    });
    expect(item.summaryName, '东区农田');
    expect(favoriteTypeLabel(item.targetType), '对象');

    final deleted = FavoriteItem.fromJson({
      'target_type': 'route',
      'target_id': 'r1',
      'created_at': '2026-12-10T08:00:00Z',
      'summary': null,
    });
    expect(deleted.summaryName, isNull);
  });

  test('NavigationPlan 解析三类步骤与室外点列', () {
    final plan = NavigationPlan.fromJson({
      'distance_m': 512.4,
      'steps': [
        {
          'kind': 'outdoor',
          'geometry': {
            'type': 'LineString',
            'coordinates': [
              [120.0, 30.0],
              [120.01, 30.01],
            ],
          },
        },
        {
          'kind': 'connector',
          'connector_type': 'elevator',
          'from_level': 1,
          'to_level': 3,
        },
        {
          'kind': 'indoor',
          'floor_id': 'f3',
          'local_geometry': {
            'type': 'LineString',
            'coordinates': [
              [0, 0],
              [5, 5],
            ],
          },
        },
      ],
      'warnings': ['部分道路未经核实'],
    });
    expect(plan.distanceM, 512.4);
    expect(plan.steps.length, 3);
    expect(plan.steps[0].outdoorPoints.length, 2);
    expect(plan.steps[1].connectorType, 'elevator');
    expect(connectorTypeLabel(plan.steps[1].connectorType), '电梯');
    expect(plan.steps[2].floorId, 'f3');
    expect(plan.warnings.single, '部分道路未经核实');

    final history = NavigationHistoryItem.fromJson({
      'id': 'h1',
      'request': {
        'origin': {'kind': 'object', 'object_id': 'o1'},
        'destination': {'kind': 'object', 'object_id': 'o2'},
        'travel_mode': 'vehicle',
        'accessible_only': true,
      },
      'result_summary': {'distance_m': 128.5, 'step_count': 2},
      'created_at': '2026-12-10T08:00:00Z',
    });
    expect(history.distanceM, 128.5);
    expect(history.travelMode, 'vehicle');
    expect(history.accessibleOnly, isTrue);
    expect(travelModeLabel(history.travelMode), '车辆');
  });
}
