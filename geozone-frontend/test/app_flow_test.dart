import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/map_canvas.dart';

const String _ts = '2026-12-01T00:00:00Z';

http.Response _json(Object body, {int status = 200}) {
  return http.Response.bytes(
    utf8.encode(jsonEncode(body)),
    status,
    headers: const {'content-type': 'application/json; charset=utf-8'},
  );
}

http.Response _error(int status, String code, String message) {
  return _json({
    'code': code,
    'message': message,
    'request_id': 'test-req',
    'details': null,
  }, status: status);
}

/// 内存假后端：按接口文档路径返回固定数据并记录请求，覆盖首版全部接口。
class FakeBackend {
  final List<http.Request> requests = <http.Request>[];

  final List<Map<String, dynamic>> workspaces = [
    {
      'id': 'w1',
      'name': '个人空间',
      'type': 'personal',
      'role': 'owner',
      'member_count': 1,
      'created_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> projects = [
    {
      'id': 'p1',
      'workspace_id': 'w1',
      'name': '演示村庄',
      'description': '冒烟演示项目',
      'status': 'active',
      'role': 'owner',
      'object_count': 2,
      'created_by': 'u1',
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> types = [
    {
      'id': 't1',
      'project_id': 'p1',
      'code': 'farm',
      'name': '农田',
      'icon': null,
      'geometry_kind': 'polygon',
      'is_system': false,
      'attributes': <Object>[],
    },
    {
      'id': 't2',
      'project_id': 'p1',
      'code': 'poi',
      'name': '地点',
      'icon': null,
      'geometry_kind': 'point',
      'is_system': false,
      'attributes': <Object>[],
    },
  ];

  final List<Map<String, dynamic>> regions = [
    {
      'id': 'r1',
      'project_id': 'p1',
      'parent_id': null,
      'name': '东区',
      'geometry': {
        'type': 'MultiPolygon',
        'coordinates': [
          [
            [
              [120.0, 30.0],
              [120.05, 30.0],
              [120.05, 30.05],
              [120.0, 30.05],
              [120.0, 30.0],
            ],
          ],
        ],
      },
      'version': 1,
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> layers = [
    {
      'id': 'l1',
      'project_id': 'p1',
      'name': '默认图层',
      'order_index': 0,
      'default_visible': true,
      'style': <String, Object>{},
      'version': 1,
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> objects = [
    {
      'id': 'o1',
      'project_id': 'p1',
      'object_type_id': 't1',
      'layer_id': null,
      'region_id': 'r1',
      'parent_id': null,
      'name': '演示农田',
      'description': '东区 3 号农田',
      'geometry': {
        'type': 'Polygon',
        'coordinates': [
          [
            [120.001, 30.001],
            [120.011, 30.001],
            [120.011, 30.011],
            [120.001, 30.011],
            [120.001, 30.001],
          ],
        ],
      },
      'local_geometry': null,
      'floor_id': null,
      'tags': ['农田'],
      'style': <String, Object>{},
      'custom_attributes': <String, Object>{},
      'visibility': 'private',
      'status': 'draft',
      'version': 1,
      'owner_id': 'u1',
      'created_at': _ts,
      'updated_at': _ts,
    },
    {
      'id': 'o2',
      'project_id': 'p1',
      'object_type_id': 't2',
      'layer_id': null,
      'region_id': 'r1',
      'parent_id': null,
      'name': '东区泵站',
      'description': '',
      'geometry': {
        'type': 'Point',
        'coordinates': [120.02, 30.005],
      },
      'local_geometry': null,
      'floor_id': null,
      'tags': <String>[],
      'style': <String, Object>{},
      'custom_attributes': <String, Object>{},
      'visibility': 'private',
      'status': 'draft',
      'version': 1,
      'owner_id': 'u1',
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> favorites = [];
  final List<Map<String, dynamic>> history = [];
  int _seq = 0;

  Map<String, dynamic> _tokenResponse() {
    return {
      'access_token': 'access-1',
      'token_type': 'Bearer',
      'expires_in': 900,
      'refresh_token': 'refresh-1',
      'user': {
        'id': 'u1',
        'username': 'demo',
        'nickname': '演示用户',
        'avatar_url': null,
      },
    };
  }

  Map<String, dynamic> _page(List<Map<String, dynamic>> items, Map<String, String> query) {
    return {
      'items': items,
      'page': int.tryParse(query['page'] ?? '1') ?? 1,
      'page_size': int.tryParse(query['page_size'] ?? '20') ?? 20,
      'total': items.length,
    };
  }

  Map<String, dynamic> _favoriteOut(Map<String, dynamic> favorite) {
    final copy = Map<String, dynamic>.from(favorite);
    if (favorite['target_type'] == 'object') {
      final matches = objects.where((object) => object['id'] == favorite['target_id']);
      copy['summary'] = matches.isEmpty
          ? null
          : {
              'id': matches.first['id'],
              'name': matches.first['name'],
              'project_id': matches.first['project_id'],
              'floor_id': null,
            };
    } else {
      copy['summary'] = null;
    }
    return copy;
  }

  Future<http.Response> handle(http.Request request) async {
    requests.add(request);
    final path = request.url.path;
    final method = request.method;
    final query = request.url.queryParameters;
    Map<String, dynamic> body = <String, dynamic>{};
    if (request.body.isNotEmpty) {
      body = jsonDecode(request.body) as Map<String, dynamic>;
    }

    if (method == 'POST' && path == '/api/v1/auth/login') {
      if (body['username_or_email'] == 'demo' &&
          body['password'] == 'Password123') {
        return _json(_tokenResponse());
      }
      return _error(401, 'INVALID_CREDENTIALS', '用户名或密码不正确');
    }
    if (request.headers['Authorization'] != 'Bearer access-1') {
      return _error(401, 'TOKEN_EXPIRED', '访问令牌已过期');
    }
    if (method == 'POST' && path == '/api/v1/auth/logout') {
      return http.Response('', 204);
    }
    if (method == 'GET' && path == '/api/v1/users/me') {
      return _json({
        'id': 'u1',
        'username': 'demo',
        'email': 'demo@example.com',
        'nickname': '演示用户',
        'avatar_url': null,
        'created_at': _ts,
      });
    }
    if (method == 'GET' && path == '/api/v1/workspaces') {
      return _json(_page(workspaces, query));
    }
    if (method == 'POST' && path == '/api/v1/workspaces') {
      final workspace = {
        'id': 'w${++_seq}',
        'name': body['name'],
        'type': 'team',
        'role': 'owner',
        'member_count': 1,
        'created_at': _ts,
      };
      workspaces.add(workspace);
      return _json(workspace, status: 201);
    }
    if (method == 'GET' && path == '/api/v1/projects') {
      final workspaceId = query['workspace_id'];
      final filtered = workspaceId == null
          ? projects
          : projects.where((p) => p['workspace_id'] == workspaceId).toList();
      return _json(_page(filtered, query));
    }
    if (method == 'POST' && path == '/api/v1/projects') {
      final project = {
        'id': 'p${++_seq}',
        'workspace_id': body['workspace_id'],
        'name': body['name'],
        'description': body['description'] ?? '',
        'status': 'active',
        'role': 'owner',
        'object_count': 0,
        'created_by': 'u1',
        'created_at': _ts,
        'updated_at': _ts,
      };
      projects.add(project);
      return _json(project, status: 201);
    }
    if (method == 'GET' && path == '/api/v1/object-types/platform') {
      return _json(<Object>[]);
    }

    final projectChild = RegExp(
      r'^/api/v1/projects/([^/]+)/(objects|regions|layers|object-types)$',
    ).firstMatch(path);
    if (projectChild != null) {
      final projectId = projectChild.group(1)!;
      final resource = projectChild.group(2)!;
      if (method == 'GET') {
        switch (resource) {
          case 'objects':
            final items = objects
                .where((object) => object['project_id'] == projectId)
                .toList();
            return _json({..._page(items, query), 'next_since': null});
          case 'regions':
            return _json(
              regions.where((region) => region['project_id'] == projectId).toList(),
            );
          case 'layers':
            return _json(
              layers.where((layer) => layer['project_id'] == projectId).toList(),
            );
          case 'object-types':
            return _json(
              types.where((type) => type['project_id'] == projectId).toList(),
            );
        }
      }
      if (method == 'POST' && resource == 'objects') {
        final object = {
          'id': 'o${++_seq}',
          'project_id': projectId,
          'object_type_id': body['object_type_id'],
          'layer_id': body['layer_id'],
          'region_id': null,
          'parent_id': null,
          'name': body['name'],
          'description': body['description'] ?? '',
          'geometry': body['geometry'],
          'local_geometry': null,
          'floor_id': null,
          'tags': <Object>[],
          'style': <String, Object>{},
          'custom_attributes': body['custom_attributes'] ?? <String, Object>{},
          'visibility': 'private',
          'status': 'draft',
          'version': 1,
          'owner_id': 'u1',
          'created_at': _ts,
          'updated_at': _ts,
        };
        objects.add(object);
        return _json(object, status: 201);
      }
      if (method == 'POST' && resource == 'layers') {
        final layer = {
          'id': 'l${++_seq}',
          'project_id': projectId,
          'name': body['name'],
          'order_index': layers.length,
          'default_visible': body['default_visible'] ?? true,
          'style': <String, Object>{},
          'version': 1,
          'created_at': _ts,
          'updated_at': _ts,
        };
        layers.add(layer);
        return _json(layer, status: 201);
      }
      if (method == 'POST' && resource == 'object-types') {
        final type = {
          'id': 't${++_seq}',
          'project_id': projectId,
          'code': body['code'],
          'name': body['name'],
          'icon': null,
          'geometry_kind': body['geometry_kind'],
          'is_system': false,
          'attributes': body['attributes'] ?? <Object>[],
        };
        types.add(type);
        return _json(type, status: 201);
      }
    }

    final layerMatch = RegExp(r'^/api/v1/layers/([^/]+)$').firstMatch(path);
    if (layerMatch != null) {
      final layerId = layerMatch.group(1)!;
      final index = layers.indexWhere((layer) => layer['id'] == layerId);
      if (index == -1) {
        return _error(404, 'NOT_FOUND', '图层不存在');
      }
      if (method == 'PATCH') {
        final layer = layers[index];
        if (body['expected_version'] != layer['version']) {
          return _error(409, 'OBJECT_VERSION_CONFLICT', '图层已被他人修改');
        }
        if (body.containsKey('default_visible')) {
          layer['default_visible'] = body['default_visible'];
        }
        layer['version'] = (layer['version'] as int) + 1;
        return _json(layer);
      }
      if (method == 'DELETE') {
        layers.removeAt(index);
        return http.Response('', 204);
      }
    }

    final objectMatch = RegExp(r'^/api/v1/objects/([^/]+)$').firstMatch(path);
    if (objectMatch != null && method == 'GET') {
      final objectId = objectMatch.group(1);
      final matches = objects.where((object) => object['id'] == objectId);
      if (matches.isEmpty) {
        return _error(404, 'NOT_FOUND', '对象不存在');
      }
      return _json(matches.first);
    }

    if (method == 'GET' && path == '/api/v1/favorites') {
      return _json(_page(favorites.map(_favoriteOut).toList(), query));
    }
    if (method == 'POST' && path == '/api/v1/favorites') {
      final existing = favorites.where(
        (item) =>
            item['target_type'] == body['target_type'] &&
            item['target_id'] == body['target_id'],
      );
      if (existing.isNotEmpty) {
        return _json(_favoriteOut(existing.first));
      }
      final favorite = {
        'target_type': body['target_type'],
        'target_id': body['target_id'],
        'created_at': _ts,
      };
      favorites.add(favorite);
      return _json(_favoriteOut(favorite), status: 201);
    }
    final favoriteMatch = RegExp(
      r'^/api/v1/favorites/(object|route|region)/([^/]+)$',
    ).firstMatch(path);
    if (favoriteMatch != null && method == 'DELETE') {
      favorites.removeWhere(
        (item) =>
            item['target_type'] == favoriteMatch.group(1) &&
            item['target_id'] == favoriteMatch.group(2),
      );
      return http.Response('', 204);
    }

    if (method == 'GET' && path == '/api/v1/search') {
      final q = query['q'] ?? '';
      final items = <Map<String, dynamic>>[];
      for (final object in objects) {
        if (q.isNotEmpty && !(object['name'] as String).contains(q)) {
          continue;
        }
        final typeMatches = types.where(
          (type) => type['id'] == object['object_type_id'],
        );
        items.add({
          'id': object['id'],
          'name': object['name'],
          'object_type': typeMatches.isEmpty ? 'unknown' : typeMatches.first['code'],
          'context': {
            'project': '演示村庄',
            'region': '东区',
            'building': null,
            'floor': null,
          },
          'geometry': object['geometry'],
          'score': 0.92,
        });
      }
      return _json({
        'items': items,
        'page': 1,
        'page_size': 30,
        'total': items.length,
      });
    }

    if (method == 'POST' && path == '/api/v1/navigation/plan') {
      final plan = {
        'distance_m': 128.5,
        'steps': [
          {
            'kind': 'outdoor',
            'geometry': {
              'type': 'LineString',
              'coordinates': [
                [120.001, 30.001],
                [120.02, 30.005],
              ],
            },
          },
        ],
        'warnings': ['部分道路未经核实'],
      };
      history.add({
        'id': 'h${++_seq}',
        'request': body,
        'result_summary': {'distance_m': 128.5, 'step_count': 1},
        'created_at': _ts,
      });
      return _json(plan);
    }
    if (method == 'GET' && path == '/api/v1/navigation/history') {
      return _json(_page(history, query));
    }
    final historyMatch = RegExp(
      r'^/api/v1/navigation/history/([^/]+)$',
    ).firstMatch(path);
    if (historyMatch != null && method == 'DELETE') {
      history.removeWhere((item) => item['id'] == historyMatch.group(1));
      return http.Response('', 204);
    }

    return _error(404, 'NOT_FOUND', '未匹配的假后端路径: $method $path');
  }
}

ApiClient _buildApi(FakeBackend backend, MemoryTokenStore store) {
  return ApiClient(
    baseUrl: 'http://test.local',
    httpClient: MockClient(backend.handle),
    tokenStore: store,
  );
}

void main() {
  testWidgets('未登录显示登录页：校验失败提示，登录后进入地图主壳', (tester) async {
    final backend = FakeBackend();
    final store = MemoryTokenStore();
    final state = AppState(api: _buildApi(backend, store));
    await tester.pumpWidget(GeozoneApp(state: state));
    await tester.pumpAndSettle();

    expect(find.text('登录 GEOZONE'), findsOneWidget);
    expect(find.byType(NavigationBar), findsNothing);

    await tester.tap(find.byKey(const Key('auth_submit')));
    await tester.pumpAndSettle();
    expect(find.text('请输入用户名或邮箱'), findsOneWidget);
    expect(find.text('请输入密码'), findsOneWidget);

    await tester.enterText(find.byKey(const Key('login_identifier')), 'demo');
    await tester.enterText(
      find.byKey(const Key('login_password')),
      'WrongPass1',
    );
    await tester.tap(find.byKey(const Key('auth_submit')));
    await tester.pumpAndSettle();
    expect(find.text('用户名/邮箱或密码不正确'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('login_password')),
      'Password123',
    );
    await tester.tap(find.byKey(const Key('auth_submit')));
    await tester.pumpAndSettle();

    expect(state.status, AppStatus.authenticated);
    expect(store.tokens?.accessToken, 'access-1');
    expect(find.text('演示农田'), findsOneWidget);
    expect(find.byType(MapCanvas), findsOneWidget);
  });

  testWidgets('PC 宽屏主流程：选中/收藏/搜索/导航规划/图层/收藏/退出', (tester) async {
    tester.view.physicalSize = const Size(1366, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final backend = FakeBackend();
    final store = MemoryTokenStore(
      initial: const StoredTokens(
        accessToken: 'access-1',
        refreshToken: 'refresh-1',
      ),
    );
    final state = AppState(api: _buildApi(backend, store));
    await tester.pumpWidget(GeozoneApp(state: state));
    await tester.pumpAndSettle();

    // 宽屏：左侧导航栏 + 中央地图画布 + 右侧对象面板
    expect(find.byType(NavigationRail), findsOneWidget);
    expect(find.byType(MapCanvas), findsOneWidget);
    expect(find.text('对象列表'), findsOneWidget);
    expect(find.text('演示农田'), findsOneWidget);

    // 选中对象 → 右侧详情
    await tester.tap(find.text('演示农田'));
    await tester.pumpAndSettle();
    expect(find.text('设为起点'), findsOneWidget);
    expect(find.text('设为终点'), findsOneWidget);
    expect(find.text('版本'), findsOneWidget);

    // 收藏切换（POST /favorites）
    await tester.tap(find.byKey(const Key('favorite_toggle')));
    await tester.pumpAndSettle();
    expect(find.text('取消收藏'), findsOneWidget);
    expect(backend.favorites.length, 1);

    // 搜索（GET /search）
    await tester.enterText(find.byKey(const Key('map_search_field')), '农田');
    await tester.tap(find.byKey(const Key('map_search_button')));
    await tester.pumpAndSettle();
    expect(find.text('搜索结果'), findsOneWidget);
    final searchRequest = backend.requests.lastWhere(
      (request) => request.url.path == '/api/v1/search',
    );
    expect(searchRequest.url.queryParameters['q'], '农田');

    // 设为起点 → 自动切到导航页
    await tester.tap(find.text('设为起点'));
    await tester.pumpAndSettle();
    expect(find.text('路线规划'), findsOneWidget);
    expect(find.text('清空选择'), findsOneWidget);

    // 回地图选第二个对象设为终点
    await tester.tap(find.text('地图'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('关闭详情'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('东区泵站'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('设为终点'));
    await tester.pumpAndSettle();

    // 路线规划
    await tester.tap(find.byKey(const Key('plan_button')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('plan_result_card')), findsOneWidget);
    expect(find.text('128.5 m'), findsOneWidget);
    expect(find.text('部分道路未经核实'), findsOneWidget);
    expect(find.text('室外路段'), findsOneWidget);
    final planRequest = backend.requests.lastWhere(
      (request) => request.url.path == '/api/v1/navigation/plan',
    );
    final planBody = jsonDecode(planRequest.body) as Map<String, dynamic>;
    expect((planBody['origin'] as Map<String, dynamic>)['object_id'], 'o1');
    expect(
      (planBody['destination'] as Map<String, dynamic>)['object_id'],
      'o2',
    );

    // 图层页：新建 + 切换默认可见（乐观锁 PATCH）
    await tester.tap(find.text('图层'));
    await tester.pumpAndSettle();
    expect(find.text('图层管理'), findsOneWidget);
    expect(find.text('默认图层'), findsOneWidget);
    await tester.tap(find.byKey(const Key('new_layer_button')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('layer_name_field')), '道路图层');
    await tester.tap(find.byKey(const Key('layer_create_submit')));
    await tester.pumpAndSettle();
    expect(find.text('道路图层'), findsOneWidget);

    await tester.tap(find.byType(Switch).last);
    await tester.pumpAndSettle();
    final patchRequest = backend.requests.lastWhere(
      (request) =>
          request.method == 'PATCH' &&
          request.url.path.startsWith('/api/v1/layers/'),
    );
    final patchBody = jsonDecode(patchRequest.body) as Map<String, dynamic>;
    expect(patchBody['default_visible'], isFalse);
    expect(patchBody['expected_version'], 1);

    // 收藏页
    await tester.tap(find.text('收藏'));
    await tester.pumpAndSettle();
    expect(find.text('我的收藏'), findsOneWidget);
    expect(find.text('演示农田'), findsOneWidget);

    // 我的页 + 退出登录
    await tester.tap(find.text('我的'));
    await tester.pumpAndSettle();
    expect(find.text('演示用户'), findsWidgets);
    expect(find.text('个人空间'), findsWidgets);
    await tester.tap(find.byKey(const Key('logout_button')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('退出'));
    await tester.pumpAndSettle();
    expect(find.text('登录 GEOZONE'), findsOneWidget);
    expect(store.tokens, isNull);
  });

  testWidgets('窄屏布局使用底部导航栏，可切换到我的页', (tester) async {
    final backend = FakeBackend();
    final store = MemoryTokenStore(
      initial: const StoredTokens(
        accessToken: 'access-1',
        refreshToken: 'refresh-1',
      ),
    );
    final state = AppState(api: _buildApi(backend, store));
    await tester.pumpWidget(GeozoneApp(state: state));
    await tester.pumpAndSettle();

    expect(find.byType(NavigationBar), findsOneWidget);
    expect(find.byType(NavigationRail), findsNothing);
    await tester.tap(find.text('我的').last);
    await tester.pumpAndSettle();
    expect(find.text('演示用户'), findsWidgets);
  });
}
