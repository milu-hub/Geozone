import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/state/app_state.dart';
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
  testWidgets('室外地图编辑器：绘制面→编辑几何→撤销/恢复→删除', (tester) async {
    final backend = FakeBackend();
    await _pumpApp(tester, backend);

    Rect canvasRect() => tester.getRect(find.byType(MapCanvas));

    // 绘制面
    await tester.tap(find.byKey(const Key('map_draw_polygon')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('map_draw_type_dropdown')), findsOneWidget);
    await tester.tap(find.byKey(const Key('map_draw_type_submit')));
    await tester.pumpAndSettle();
    var rect = canvasRect();
    await tester.tapAt(rect.center + const Offset(-60, -40));
    await tester.pump();
    await tester.tapAt(rect.center + const Offset(60, -40));
    await tester.pump();
    await tester.tapAt(rect.center + const Offset(60, 40));
    await tester.pump();
    await tester.tap(find.byKey(const Key('map_draw_finish')));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('outdoor_object_name_field')),
      '消防区域',
    );
    await tester.tap(find.byKey(const Key('outdoor_object_submit')));
    await tester.pumpAndSettle();

    expect(find.text('消防区域'), findsWidgets);
    final createPosts = backend.requests
        .where(
          (request) =>
              request.method == 'POST' &&
              request.url.path.endsWith('/objects'),
        )
        .toList();
    expect(createPosts, isNotEmpty);
    final createBody =
        jsonDecode(createPosts.last.body) as Map<String, dynamic>;
    expect((createBody['geometry'] as Map<String, dynamic>)['type'], 'Polygon');

    // 进入编辑几何
    await tester.tap(find.byKey(const Key('object_edit_geometry')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('map_edit_done')), findsOneWidget);
    var canvas = tester.widget<MapCanvas>(find.byType(MapCanvas));
    expect(canvas.editablePoints.length, 3);

    // 顶点拖拽（直接调用画布回调模拟）
    canvas.onVertexDragEnd!(0, const LatLng(30.03, 120.03));
    await tester.pumpAndSettle();
    List<Map<String, dynamic>> patchBodies() => backend.requests
        .where(
          (request) =>
              request.method == 'PATCH' &&
              request.url.path.startsWith('/api/v1/objects/'),
        )
        .map((request) => jsonDecode(request.body) as Map<String, dynamic>)
        .toList();
    var patches = patchBodies();
    expect(patches, isNotEmpty);
    final ringAfter =
        (patches.last['geometry']['coordinates'] as List).first as List;
    expect(ringAfter.first, [120.03, 30.03]);

    // 撤销 → 恢复
    await tester.tap(find.byKey(const Key('map_undo')));
    await tester.pumpAndSettle();
    patches = patchBodies();
    final ringUndo =
        (patches.last['geometry']['coordinates'] as List).first as List;
    expect(ringUndo.first, isNot([120.03, 30.03]));

    await tester.tap(find.byKey(const Key('map_redo')));
    await tester.pumpAndSettle();
    patches = patchBodies();
    final ringRedo =
        (patches.last['geometry']['coordinates'] as List).first as List;
    expect(ringRedo.first, [120.03, 30.03]);

    // 删除
    await tester.tap(find.byKey(const Key('object_delete')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('删除').last);
    await tester.pumpAndSettle();
    expect(find.text('消防区域'), findsNothing);
  });
}
