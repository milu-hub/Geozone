import 'package:flutter_test/flutter_test.dart';

import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/core/local_projection.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/models/indoor.dart';
import 'package:geozone_frontend/models/json_utils.dart';
import 'package:geozone_frontend/state/indoor_editor_state.dart';
import 'package:geozone_frontend/state/app_state.dart';

import 'test_png.dart';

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


      // ---- 室内二维地图编辑器（M1~M6）：建筑/楼层/锚定/空间/门/连接/连接器 ----
      final indoor = IndoorEditorState(
        api: api,
        projectId: state.selectedProject!.id,
        typeCodeOf: state.objectTypeCode,
        anchorPollInterval: const Duration(milliseconds: 200),
        anchorMaxAttempts: 100,
      );
      await indoor.loadBuildings();
      expect(indoor.buildings, isEmpty);
      final building = await indoor.createBuilding(
        name: '联调教学楼',
        buildingType: 'school',
        address: '东区',
        lat: 30.0,
        lng: 120.0,
      );
      expect(building.id, isNotEmpty);
      expect(indoor.building?.id, building.id);
      final floor1 = await indoor.createFloor(
        name: '1F',
        levelIndex: 1,
        planeWidthM: 30,
        planeHeightM: 20,
        heightM: 3.5,
      );
      final floor2 = await indoor.createFloor(
        name: '2F',
        levelIndex: 2,
        planeWidthM: 30,
        planeHeightM: 20,
      );
      expect(indoor.floors.length, 2);
      await indoor.selectFloor(floor1.id);
      expect(indoor.activeFloorId, floor1.id);

      final spaceA = await indoor.createSpace(
        name: '101 教室',
        spaceType: 'room',
        ring: const [
          LocalPoint(2, 2),
          LocalPoint(10, 2),
          LocalPoint(10, 8),
          LocalPoint(2, 8),
        ],
      );
      final spaceB = await indoor.createSpace(
        name: '102 教室',
        spaceType: 'room',
        ring: const [
          LocalPoint(12, 2),
          LocalPoint(20, 2),
          LocalPoint(20, 8),
          LocalPoint(12, 8),
        ],
      );
      expect(indoor.spaces.length, 2);
      expect(spaceAreaOf(spaceA), closeTo(48, 0.01));
      final renamedSpace = await indoor.updateSpace(
        spaceB,
        name: '102 实验室',
        spaceType: 'office',
      );
      expect(renamedSpace.version, 2);
      expect(spaceTypeOf(renamedSpace), 'office');

      final door = await indoor.createDoor(
        name: '101 门',
        point: const LocalPoint(11, 5),
        spaceAId: spaceA.id,
        spaceBId: spaceB.id,
        isEntrance: true,
        openingStatus: 'open',
      );
      expect(doorIsEntranceOf(door), isTrue);
      final updatedDoor = await indoor.updateDoor(
        door,
        name: '101 入口',
        point: const LocalPoint(11.2, 5.1),
        spaceAId: spaceA.id,
        spaceBId: renamedSpace.id,
        isEntrance: true,
        openingStatus: 'closed',
      );
      expect(updatedDoor.version, 2);
      expect(doorOpeningStatusOf(updatedDoor), 'closed');

      final connection = await indoor.createConnection(
        spaceAId: spaceA.id,
        spaceBId: renamedSpace.id,
        connectionType: 'walkable',
        isOpen: true,
      );
      expect(indoor.connections.length, 1);
      final closedConnection = await indoor.updateConnection(
        connection,
        isOpen: false,
      );
      expect(closedConnection.isOpen, isFalse);

      final anchorResult = await indoor.setFloorAnchor(
        indoor.activeFloor!,
        controlPoints: const [
          {
            'local': {'x': 0, 'y': 0},
            'global': {'lat': 31.2, 'lng': 121.4},
          },
          {
            'local': {'x': 100, 'y': 0},
            'global': {'lat': 31.2, 'lng': 121.5},
          },
          {
            'local': {'x': 0, 'y': 100},
            'global': {'lat': 31.3, 'lng': 121.4},
          },
        ],
      );
      expect(asInt(anchorResult['updated']), greaterThanOrEqualTo(3));
      expect(asDouble(indoor.activeFloor!.anchor['a']), closeTo(0.001, 1e-9));
      expect(asDouble(indoor.activeFloor!.anchor['c']), closeTo(121.4, 1e-9));

      // 楼层底图（P1）：直传→确认→绑定→校准→重读→移除
      final planBound = await indoor.uploadFloorPlan(
        indoor.activeFloor!,
        bytes: testFloorPlanPngBytes,
        filename: 'live_plan.png',
        mime: 'image/png',
      );
      expect(planBound.baseAttachmentId, isNotNull);
      expect(indoor.baseMapImage, isNotNull);
      expect(indoor.baseMapImage!.width, 2);
      expect(indoor.baseMapImage!.height, 1);
      // 2:1 图片适配 30×20 平面：宽 30、高 15、中心 (15,10)
      expect(indoor.activeBaseMapPlacement?.widthM, 30);
      expect(indoor.activeBaseMapPlacement?.heightM, 15);
      expect(indoor.activeBaseMapPlacement?.centerX, 15);
      expect(indoor.activeBaseMapPlacement?.centerY, 10);
      final calibrated = await indoor.updateFloorBaseMap(
        indoor.activeFloor!,
        const BaseMapPlacement(
          centerX: 12,
          centerY: 9,
          widthM: 20,
          heightM: 10,
          rotationDeg: 30,
        ),
      );
      expect(calibrated.baseMapPlacement?.rotationDeg, 30);
      expect(indoor.activeBaseMapPlacement?.widthM, 20);
      await indoor.openBuilding(indoor.building!.id);
      expect(indoor.activeBaseMapPlacement?.heightM, 10);
      expect(indoor.activeBaseMapPlacement?.rotationDeg, 30);
      expect(indoor.baseMapImage, isNotNull);
      final planRemoved = await indoor.removeFloorPlan(indoor.activeFloor!);
      expect(planRemoved.baseAttachmentId, isNull);
      expect(planRemoved.baseMapPlacement, isNull);
      expect(indoor.baseMapImage, isNull);

      // 自定义室内对象/区域（P1）：类型 + 面对象 + 编辑 + 删除
      final zoneType = await indoor.createObjectType(
        code: 'zone_live',
        name: '联调区域',
        geometryKind: 'polygon',
      );
      final zoneObj = await indoor.createCustomObject(
        objectTypeId: zoneType.id,
        name: '联调消防分区',
        localGeometry: polygonGeometryFromRing(const [
          LocalPoint(1, 1),
          LocalPoint(9, 1),
          LocalPoint(9, 6),
          LocalPoint(1, 6),
        ]),
      );
      expect(zoneObj.floorId, indoor.activeFloorId);
      expect(indoor.customObjects.length, 1);
      final zoneRenamed = await indoor.updateCustomObjectAttrs(
        zoneObj,
        name: '联调消防分区（改）',
      );
      expect(zoneRenamed.version, 2);
      await indoor.deleteObject(indoor.customObjects.single);
      expect(indoor.customObjects, isEmpty);

      final connector = await indoor.createConnector(
        name: '联调电梯',
        connectorType: 'elevator',
        positions: const [
          ConnectorPosition(levelIndex: 1, x: 5, y: 5),
          ConnectorPosition(levelIndex: 2, x: 5, y: 5),
        ],
        accessible: true,
      );
      expect(connector.floorIds, [1, 2]);
      expect(indoor.connectors.any((item) => item.id == connector.id), isTrue);
      final updatedConnector = await indoor.updateConnector(
        connector,
        isOpen: false,
        accessible: false,
      );
      expect(updatedConnector.version, 2);
      expect(updatedConnector.isOpen, isFalse);

      // 楼层删除守卫：被连接器引用时 422
      await expectLater(
        indoor.deleteFloor(floor2),
        throwsA(
          isA<ApiException>().having(
            (error) => error.code,
            'code',
            'VALIDATION_ERROR',
          ),
        ),
      );
      await indoor.deleteConnector(updatedConnector);
      await indoor.deleteFloor(floor2);
      expect(indoor.floors.any((floor) => floor.id == floor2.id), isFalse);
      indoor.dispose();

      await state.logout();
      expect(state.status, AppStatus.unauthenticated);
    },
    skip: _live ? false : '需要本地后端（--dart-define=LIVE_API=true）',
  );
}
