import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/indoor_canvas.dart';
import 'package:geozone_frontend/ui/widgets/map_canvas.dart';

import 'fake_backend.dart';

Future<AppState> _pumpApp(WidgetTester tester, FakeBackend backend) async {
  tester.view.physicalSize = const Size(1366, 900);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final store = MemoryTokenStore(
    initial: const StoredTokens(
      accessToken: 'access-1',
      refreshToken: 'refresh-1',
    ),
  );
  final api = ApiClient(
    baseUrl: 'http://test.local',
    httpClient: MockClient(backend.handle),
    tokenStore: store,
  );
  final state = AppState(api: api);
  await tester.pumpWidget(GeozoneApp(state: state));
  await tester.pumpAndSettle();
  return state;
}

void main() {
  testWidgets('室内二维编辑器主流程：建筑→楼层→空间绘制→门→连接→锚定→连接器→返回', (tester) async {
    final backend = FakeBackend();
    await _pumpApp(tester, backend);

    // 从地图页进入室内工作台
    await tester.tap(find.byKey(const Key('open_indoor_button')));
    await tester.pumpAndSettle();
    expect(find.text('室内地图'), findsOneWidget);
    expect(find.text('还没有建筑'), findsOneWidget);

    // 新建建筑并进入
    await tester.tap(find.byKey(const Key('new_building_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('building_name_field')),
      '1 号教学楼',
    );
    await tester.enterText(
      find.byKey(const Key('building_type_field')),
      'school',
    );
    await tester.tap(find.byKey(const Key('building_create_submit')));
    await tester.pumpAndSettle();
    expect(find.text('1 号教学楼'), findsOneWidget);
    expect(find.text('还没有楼层'), findsOneWidget);

    // 新建 1F、2F
    await tester.tap(find.byKey(const Key('new_floor_button')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('floor_name_field')), '1F');
    await tester.enterText(
      find.byKey(const Key('floor_height_m_field')),
      '3.6',
    );
    await tester.tap(find.byKey(const Key('floor_submit')));
    await tester.pumpAndSettle();
    expect(find.textContaining('1F（1）'), findsOneWidget);
    expect(find.byKey(const Key('indoor_canvas')), findsOneWidget);

    await tester.tap(find.byKey(const Key('new_floor_button')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('floor_name_field')), '2F');
    await tester.enterText(find.byKey(const Key('floor_level_field')), '2');
    await tester.tap(find.byKey(const Key('floor_submit')));
    await tester.pumpAndSettle();
    expect(find.textContaining('2F（2）'), findsOneWidget);

    // 绘制第一个空间
    Rect canvasRect() =>
        tester.getRect(find.byKey(const Key('indoor_canvas')));
    await tester.tap(find.byKey(const Key('tool_space')));
    await tester.pumpAndSettle();
    var rect = canvasRect();
    await tester.tapAt(rect.topLeft + const Offset(160, 160));
    await tester.pump();
    await tester.tapAt(rect.topLeft + const Offset(280, 160));
    await tester.pump();
    await tester.tapAt(rect.topLeft + const Offset(280, 270));
    await tester.pump();
    expect(find.textContaining('顶点 3'), findsOneWidget);
    await tester.tap(find.byKey(const Key('finish_drawing_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('space_name_field')),
      '201 教室',
    );
    await tester.tap(find.byKey(const Key('space_submit')));
    await tester.pumpAndSettle();
    expect(find.text('201 教室'), findsWidgets);
    expect(find.text('空间详情'), findsOneWidget);

    // 顶点拖拽编辑：拖动选中空间的第一个顶点后 PATCH 本地几何
    final patchBefore = backend.requests
        .where(
          (request) =>
              request.method == 'PATCH' &&
              request.url.path.startsWith('/api/v1/spaces/'),
        )
        .length;
    rect = canvasRect();
    await tester.dragFrom(
      rect.topLeft + const Offset(160, 160),
      const Offset(-20, -20),
    );
    await tester.pumpAndSettle();
    final spacePatches = backend.requests
        .where(
          (request) =>
              request.method == 'PATCH' &&
              request.url.path.startsWith('/api/v1/spaces/'),
        )
        .toList();
    expect(spacePatches.length, patchBefore + 1);
    expect(
      (jsonDecode(spacePatches.last.body) as Map<String, dynamic>)
          .containsKey('local_geometry'),
      isTrue,
    );
    expect(find.text('已更新空间边界'), findsOneWidget);

    // 绘制第二个空间
    await tester.tap(find.byKey(const Key('tool_space')));
    await tester.pumpAndSettle();
    rect = canvasRect();
    await tester.tapAt(rect.topLeft + const Offset(420, 170));
    await tester.pump();
    await tester.tapAt(rect.topLeft + const Offset(540, 170));
    await tester.pump();
    await tester.tapAt(rect.topLeft + const Offset(540, 280));
    await tester.pump();
    await tester.tap(find.byKey(const Key('finish_drawing_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('space_name_field')),
      '202 教室',
    );
    await tester.tap(find.byKey(const Key('space_submit')));
    await tester.pumpAndSettle();
    expect(find.text('202 教室'), findsWidgets);

    // 放置门（入口）
    await tester.tap(find.byKey(const Key('tool_door')));
    await tester.pumpAndSettle();
    rect = canvasRect();
    await tester.tapAt(rect.topLeft + const Offset(350, 230));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('door_name_field')), findsOneWidget);
    await tester.enterText(find.byKey(const Key('door_name_field')), '201 门');
    await tester.tap(find.byKey(const Key('door_entrance_switch')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('door_submit')));
    await tester.pumpAndSettle();
    expect(find.text('201 门'), findsWidgets);
    expect(find.text('门详情'), findsOneWidget);

    // 依次点击两个空间创建同层连接
    await tester.tap(find.byKey(const Key('tool_connect')));
    await tester.pumpAndSettle();
    rect = canvasRect();
    await tester.tapAt(rect.topLeft + const Offset(240, 197));
    await tester.pumpAndSettle();
    expect(find.textContaining('已选起点：201 教室'), findsOneWidget);
    await tester.tapAt(rect.topLeft + const Offset(500, 207));
    await tester.pumpAndSettle();
    expect(find.text('新建同层连接'), findsOneWidget);
    await tester.tap(find.byKey(const Key('connection_submit')));
    await tester.pumpAndSettle();
    expect(find.text('201 教室 ↔ 202 教室'), findsOneWidget);

    // 楼层锚定：控制点对提交 + 任务轮询完成
    await tester.tap(find.byKey(const Key('anchor_button')));
    await tester.pumpAndSettle();
    expect(find.textContaining('楼层锚定'), findsOneWidget);
    await tester.tap(find.byKey(const Key('anchor_add_point')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('anchor_lx_2')), '0');
    await tester.enterText(find.byKey(const Key('anchor_ly_2')), '100');
    await tester.enterText(find.byKey(const Key('anchor_lng_2')), '121.4');
    await tester.enterText(find.byKey(const Key('anchor_lat_2')), '31.3');
    await tester.tap(find.byKey(const Key('anchor_submit')));
    await tester.pumpAndSettle();
    expect(find.textContaining('锚定已完成'), findsOneWidget);

    // 新建跨层连接器（两层默认选中，落点默认平面中心）
    await tester.ensureVisible(find.byKey(const Key('new_connector_button')));
    await tester.tap(find.byKey(const Key('new_connector_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('connector_name_field')),
      '东侧电梯',
    );
    expect(find.byKey(const Key('connector_x_1')), findsOneWidget);
    expect(find.byKey(const Key('connector_x_2')), findsOneWidget);
    await tester.enterText(find.byKey(const Key('connector_x_2')), '22');
    await tester.pump();
    await tester.tap(find.byKey(const Key('connector_submit')));
    await tester.pumpAndSettle();
    expect(find.text('东侧电梯'), findsWidgets);

    // 请求断言
    final paths = backend.requests
        .where((request) => request.method == 'POST')
        .map((request) => request.url.path)
        .toList();
    expect(paths.any((p) => p == '/api/v1/projects/p1/buildings'), isTrue);
    expect(paths.where((p) => p.endsWith('/floors')).length, 2);
    expect(paths.where((p) => p.endsWith('/spaces')).length, 2);
    expect(paths.where((p) => p.endsWith('/doors')).length, 1);
    expect(paths.where((p) => p.endsWith('/connections')).length, 1);
    expect(paths.where((p) => p.endsWith('/connectors')).length, 1);
    expect(
      backend.requests.any(
        (request) => request.method == 'PUT' && request.url.path.endsWith('/anchor'),
      ),
      isTrue,
    );
    final connectorPost = backend.requests.lastWhere(
      (request) =>
          request.method == 'POST' && request.url.path.endsWith('/connectors'),
    );
    final connectorBody = jsonDecode(connectorPost.body) as Map<String, dynamic>;
    expect(connectorBody['name'], '东侧电梯');
    expect(connectorBody['floor_ids'], [1, 2]);
    final positions = connectorBody['positions'] as List;
    expect(positions.length, 2);
    expect((positions.last as Map<String, dynamic>)['x'], 22);
    expect(connectorBody['accessible'], isFalse);

    // 返回建筑列表，再返回地图页
    await tester.tap(find.byTooltip('返回建筑列表'));
    await tester.pumpAndSettle();
    expect(find.text('1 号教学楼'), findsWidgets);
    await tester.tap(find.byTooltip('返回地图'));
    await tester.pumpAndSettle();
    expect(find.byType(MapCanvas), findsOneWidget);
  });

  testWidgets('自定义室内对象与区域：点/线/面绘制', (tester) async {
    final backend = FakeBackend();
    await _pumpApp(tester, backend);

    await tester.tap(find.byKey(const Key('open_indoor_button')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('new_building_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('building_name_field')),
      '自定义楼',
    );
    await tester.tap(find.byKey(const Key('building_create_submit')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('new_floor_button')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('floor_name_field')), '1F');
    await tester.tap(find.byKey(const Key('floor_submit')));
    await tester.pumpAndSettle();

    IndoorCanvas canvas() =>
        tester.widget<IndoorCanvas>(find.byKey(const Key('indoor_canvas')));
    Rect canvasRect() => tester.getRect(find.byKey(const Key('indoor_canvas')));

    // 绘制面（已有 polygon 类型 t1）
    await tester.tap(find.byKey(const Key('tool_custom_area')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('indoor_custom_type_dropdown')), findsOneWidget);
    await tester.tap(find.byKey(const Key('indoor_custom_type_submit')));
    await tester.pumpAndSettle();
    var rect = canvasRect();
    await tester.tapAt(rect.topLeft + const Offset(160, 160));
    await tester.pump();
    await tester.tapAt(rect.topLeft + const Offset(280, 160));
    await tester.pump();
    await tester.tapAt(rect.topLeft + const Offset(280, 270));
    await tester.pump();
    await tester.tap(find.byKey(const Key('custom_finish_drawing_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('custom_object_name_field')),
      '消防分区',
    );
    await tester.tap(find.byKey(const Key('custom_object_submit')));
    await tester.pumpAndSettle();
    expect(find.text('消防分区'), findsWidgets);
    expect(canvas().customObjects.length, 1);

    // 绘制线（无 line 类型，走快速创建）
    await tester.tap(find.byKey(const Key('tool_custom_line')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('indoor_custom_type_code')), findsOneWidget);
    await tester.enterText(find.byKey(const Key('indoor_custom_type_code')), 'path');
    await tester.enterText(find.byKey(const Key('indoor_custom_type_name')), '路径');
    await tester.tap(find.byKey(const Key('indoor_custom_type_submit')));
    await tester.pumpAndSettle();
    rect = canvasRect();
    await tester.tapAt(rect.topLeft + const Offset(120, 200));
    await tester.pump();
    await tester.tapAt(rect.topLeft + const Offset(300, 300));
    await tester.pump();
    await tester.tap(find.byKey(const Key('custom_finish_drawing_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('custom_object_name_field')),
      '巡检路线',
    );
    await tester.tap(find.byKey(const Key('custom_object_submit')));
    await tester.pumpAndSettle();
    expect(find.text('巡检路线'), findsWidgets);
    expect(canvas().customObjects.length, 2);

    // 绘制点（已有 point 类型 t2）
    await tester.tap(find.byKey(const Key('tool_custom_point')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('indoor_custom_type_submit')));
    await tester.pumpAndSettle();
    rect = canvasRect();
    await tester.tapAt(rect.topLeft + const Offset(200, 120));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('custom_object_name_field')),
      '灭火器',
    );
    await tester.tap(find.byKey(const Key('custom_object_submit')));
    await tester.pumpAndSettle();
    expect(find.text('灭火器'), findsWidgets);
    expect(canvas().customObjects.length, 3);
  });
}
