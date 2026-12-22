import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/map_canvas.dart';

import 'fake_backend.dart';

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
