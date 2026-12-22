import 'package:flutter_test/flutter_test.dart';

import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/state/app_state.dart';

const bool _live = bool.fromEnvironment('LIVE_API');

/// 真实后端联调测试（默认跳过）：本地 API 运行后用
/// `flutter test test/live_backend_test.dart --dart-define=LIVE_API=true` 执行。
void main() {
  test(
    'AppState 与真实后端：注册→项目→类型→图层→对象→搜索→收藏→乐观锁→导航错误→登出',
    () async {
      final username =
          'fe_smoke_${DateTime.now().microsecondsSinceEpoch.toString()}';
      final api = ApiClient(
        baseUrl: 'http://localhost:8000',
        tokenStore: MemoryTokenStore(),
      );
      final state = AppState(api: api);
      await state.bootstrap();
      expect(state.status, AppStatus.unauthenticated);

      await state.register(
        username: username,
        email: '$username@example.com',
        password: 'Password123',
        nickname: '前端联调',
      );
      expect(state.status, AppStatus.authenticated);
      expect(state.workspaces.any((workspace) => workspace.isPersonal), isTrue);

      await state.createProject(
        workspaceId: state.selectedWorkspaceId!,
        name: '前端联调项目',
        description: 'live smoke',
      );
      expect(state.selectedProject, isNotNull);

      final type = await state.createObjectType(
        code: 'poi',
        name: '地点',
        geometryKind: 'point',
      );
      await state.createLayer(name: '默认图层');
      final defaultLayer = state.layers.first;

      final first = await state.createObject(
        name: '前端联调起点',
        objectTypeId: type.id,
        geometry: quickGeometryFor('point', const LatLng(30.0, 120.0)),
        layerId: defaultLayer.id,
      );
      final second = await state.createObject(
        name: '前端联调终点',
        objectTypeId: type.id,
        geometry: quickGeometryFor('point', const LatLng(30.01, 120.01)),
      );
      expect(state.objects.length, 2);
      expect(state.selectedObject?.id, second.id);

      await state.search('前端联调');
      expect(state.searchResults.length, greaterThanOrEqualTo(2));
      expect(state.searchResults.first.context.project, '前端联调项目');

      await state.toggleObjectFavorite(first);
      expect(state.isFavorite('object', first.id), isTrue);
      final favorite = state.favorites.firstWhere(
        (item) => item.targetId == first.id,
      );
      await state.removeFavorite(favorite);
      expect(state.isFavorite('object', first.id), isFalse);

      // 图层默认可见切换带 expected_version，服务端返回 version+1
      await state.updateLayerVisibility(defaultLayer, false);
      final toggled = state.layers.firstWhere(
        (layer) => layer.id == defaultLayer.id,
      );
      expect(toggled.defaultVisible, isFalse);
      expect(toggled.version, 2);

      // 空图层可删除
      await state.createLayer(name: '临时图层');
      final temp = state.layers.firstWhere((layer) => layer.name == '临时图层');
      await state.deleteLayer(temp);
      expect(
        state.layers.any((layer) => layer.name == '临时图层'),
        isFalse,
      );

      // 无路网的两个孤立点：规划应返回业务错误信封（而非解析异常）
      state.setNavigationEndpoint(asOrigin: true, objectId: first.id);
      state.setNavigationEndpoint(asOrigin: false, objectId: second.id);
      try {
        final plan = await state.planRoute();
        expect(plan.distanceM, greaterThanOrEqualTo(0));
      } on ApiException catch (error) {
        expect(
          error.code,
          anyOf('ROUTE_NOT_FOUND', 'ROUTE_NO_ACCESSIBLE_PATH'),
        );
      }

      await state.logout();
      expect(state.status, AppStatus.unauthenticated);
    },
    skip: _live ? false : '需要本地后端（--dart-define=LIVE_API=true）',
  );
}
