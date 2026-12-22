import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/file_picker.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/indoor_canvas.dart';

import 'fake_backend.dart';
import 'test_png.dart';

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

String _fieldText(WidgetTester tester, String key) {
  return tester
      .widget<TextField>(find.byKey(Key(key)))
      .controller!
      .text;
}

void main() {
  testWidgets('楼层底图上传→校准（比例/方向/位置）→移除', (tester) async {
    final previousPicker = pickImageFile;
    addTearDown(() => pickImageFile = previousPicker);
    pickImageFile = () async => PickedFile(
      name: 'floor_plan.png',
      mime: 'image/png',
      bytes: testFloorPlanPngBytes,
    );

    final backend = FakeBackend();
    await _pumpApp(tester, backend);

    // 进入室内工作台，新建建筑与 1F（默认平面 40×30）
    await tester.tap(find.byKey(const Key('open_indoor_button')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('new_building_button')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('building_name_field')),
      '底图测试楼',
    );
    await tester.tap(find.byKey(const Key('building_create_submit')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('new_floor_button')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('floor_name_field')), '1F');
    await tester.tap(find.byKey(const Key('floor_submit')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('indoor_canvas')), findsOneWidget);

    // 打开楼层底图对话框
    await tester.tap(find.byKey(const Key('base_map_button')));
    await tester.pumpAndSettle();
    expect(find.text('楼层底图与校准'), findsOneWidget);
    expect(find.byKey(const Key('base_map_pick_button')), findsOneWidget);

    // 选择并上传图片 → 自动按 2:1 比例适配 40×30 平面
    await tester.runAsync(() async {
      await tester.tap(find.byKey(const Key('base_map_pick_button')));
      await Future<void>.delayed(const Duration(milliseconds: 500));
    });
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('base_map_preview')), findsOneWidget);
    expect(_fieldText(tester, 'base_map_width_field'), '40');
    expect(_fieldText(tester, 'base_map_height_field'), '20');
    expect(_fieldText(tester, 'base_map_center_x_field'), '20');
    expect(_fieldText(tester, 'base_map_center_y_field'), '15');
    expect(_fieldText(tester, 'base_map_rotation_field'), '0');
    expect(find.byKey(const Key('base_map_remove_button')), findsOneWidget);
    expect(find.byKey(const Key('base_map_replace_button')), findsOneWidget);

    // 锁定宽高比时改宽度，高度联动
    await tester.enterText(
      find.byKey(const Key('base_map_width_field')),
      '30',
    );
    await tester.pump();
    expect(_fieldText(tester, 'base_map_height_field'), '15');

    // 取消锁定后单独改高度、旋转与中心位置
    await tester.tap(find.byKey(const Key('base_map_lock_aspect')));
    await tester.pump();
    await tester.enterText(
      find.byKey(const Key('base_map_height_field')),
      '12',
    );
    await tester.enterText(
      find.byKey(const Key('base_map_rotation_field')),
      '15',
    );
    await tester.enterText(
      find.byKey(const Key('base_map_center_x_field')),
      '18',
    );
    await tester.enterText(
      find.byKey(const Key('base_map_center_y_field')),
      '14',
    );
    await tester.tap(find.byKey(const Key('base_map_save_button')));
    await tester.pumpAndSettle();

    // 对话框关闭，保存请求写入 plane_size.base_map
    expect(find.byKey(const Key('base_map_save_button')), findsNothing);
    final floorPatches = backend.requests
        .where(
          (request) =>
              request.method == 'PATCH' &&
              request.url.path.startsWith('/api/v1/floors/'),
        )
        .toList();
    expect(floorPatches.length, greaterThanOrEqualTo(2));
    final savedBody =
        jsonDecode(floorPatches.last.body) as Map<String, dynamic>;
    final savedPlane = savedBody['plane_size'] as Map<String, dynamic>;
    final savedBaseMap = savedPlane['base_map'] as Map<String, dynamic>;
    expect(savedBaseMap['width_m'], 30.0);
    expect(savedBaseMap['height_m'], 12.0);
    expect(savedBaseMap['rotation_deg'], 15.0);
    expect(savedBaseMap['center_x_m'], 18.0);
    expect(savedBaseMap['center_y_m'], 14.0);

    // 画布已收到底图图片与校准摆放
    final canvas = tester.widget<IndoorCanvas>(
      find.byKey(const Key('indoor_canvas')),
    );
    expect(canvas.baseMapImage, isNotNull);
    expect(canvas.baseMapPlacement?.widthM, 30);
    expect(canvas.baseMapPlacement?.rotationDeg, 15);

    // 重新打开对话框 → 移除底图
    await tester.tap(find.byKey(const Key('base_map_button')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('base_map_preview')), findsOneWidget);
    await tester.tap(find.byKey(const Key('base_map_remove_button')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('base_map_pick_button')), findsOneWidget);

    final removePatch = backend.requests.lastWhere(
      (request) =>
          request.method == 'PATCH' &&
          request.url.path.startsWith('/api/v1/floors/'),
    );
    final removeBody =
        jsonDecode(removePatch.body) as Map<String, dynamic>;
    expect(removeBody['base_attachment_id'], isNull);
    final removePlane = removeBody['plane_size'] as Map<String, dynamic>;
    expect(removePlane.containsKey('base_map'), isFalse);

    await tester.tap(find.byKey(const Key('base_map_close_button')));
    await tester.pumpAndSettle();
    final cleared = tester.widget<IndoorCanvas>(
      find.byKey(const Key('indoor_canvas')),
    );
    expect(cleared.baseMapPlacement, isNull);
    expect(cleared.baseMapImage, isNull);
  });
}
