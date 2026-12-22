import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';

import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/local_projection.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/models/indoor.dart';
import 'package:geozone_frontend/models/json_utils.dart';
import 'package:geozone_frontend/state/indoor_editor_state.dart';

import 'fake_backend.dart';

IndoorEditorState _buildState(FakeBackend backend) {
  final api = ApiClient(
    baseUrl: 'http://test.local',
    httpClient: MockClient(backend.handle),
    tokenStore: MemoryTokenStore(
      initial: const StoredTokens(
        accessToken: 'access-1',
        refreshToken: 'refresh-1',
      ),
    ),
  );
  return IndoorEditorState(
    api: api,
    projectId: 'p1',
    typeCodeOf: backend.typeCodeFor,
    anchorPollInterval: Duration.zero,
  );
}

void main() {
  test('建筑/楼层/锚定/空间/门/连接/连接器全流程与守卫校验', () async {
    final backend = FakeBackend();
    final state = _buildState(backend);
    addTearDown(state.dispose);

    await state.loadBuildings();
    expect(state.buildings, isEmpty);

    // 建建筑（带可选经纬度点）并自动进入
    final building = await state.createBuilding(
      name: '1 号教学楼',
      buildingType: 'school',
      address: '东区 1 号',
      lat: 31.2,
      lng: 121.4,
    );
    expect(building.id, isNotEmpty);
    expect(state.buildings.length, 1);
    expect(state.building?.id, building.id);
    expect(state.building?.buildingType, 'school');
    expect(state.building?.address, '东区 1 号');
    expect(state.floors, isEmpty);
    expect(state.activeFloor, isNull);
    final buildingPost = backend.requests.lastWhere(
      (request) =>
          request.method == 'POST' &&
          request.url.path == '/api/v1/projects/p1/buildings',
    );
    final buildingBody = jsonDecode(buildingPost.body) as Map<String, dynamic>;
    expect(buildingBody['geometry'], {
      'type': 'Point',
      'coordinates': [121.4, 31.2],
    });

    // 新建 1F / 2F，创建后自动选中新楼层
    final floor1 = await state.createFloor(
      name: '1F',
      levelIndex: 1,
      planeWidthM: 40,
      planeHeightM: 30,
      heightM: 3.6,
    );
    expect(state.floors.length, 1);
    expect(state.activeFloorId, floor1.id);
    expect(state.activeFloor?.planeWidthM, 40);
    expect(state.activeFloor?.heightM, 3.6);
    final floor2 = await state.createFloor(
      name: '2F',
      levelIndex: 2,
      planeWidthM: 40,
      planeHeightM: 30,
    );
    expect(state.floors.map((f) => f.levelIndex), [1, 2]);
    expect(state.activeFloorId, floor2.id);

    // 切换楼层
    await state.selectFloor(floor1.id);
    expect(state.activeFloorId, floor1.id);

    // 编辑楼层 + 乐观锁冲突
    final updatedFloor = await state.updateFloor(
      floor1,
      name: '1F（改）',
      levelIndex: 1,
    );
    expect(updatedFloor.name, '1F（改）');
    expect(state.floors.firstWhere((f) => f.id == floor1.id).version, 2);
    await expectLater(
      state.updateFloor(floor1, name: '过期更新'),
      throwsA(
        isA<ApiException>().having(
          (error) => error.code,
          'code',
          'OBJECT_VERSION_CONFLICT',
        ),
      ),
    );
    expect(
      state.floors.firstWhere((f) => f.id == floor1.id).name,
      '1F（改）',
    );

    // 绘制与创建空间
    final space1 = await state.createSpace(
      name: '101 教室',
      spaceType: 'room',
      ring: const [
        LocalPoint(2, 2),
        LocalPoint(12, 2),
        LocalPoint(12, 8),
        LocalPoint(2, 8),
      ],
    );
    expect(space1.id, isNotEmpty);
    expect(spaceTypeOf(space1), 'room');
    expect(spaceAreaOf(space1), closeTo(60, 0.01));
    final geometry = space1.localGeometry!;
    final ring = (geometry['coordinates'] as List).first as List;
    expect(ring.length, 5);
    expect(ring.first, ring.last);

    final space2 = await state.createSpace(
      name: '102 教室',
      spaceType: 'corridor',
      ring: const [
        LocalPoint(14, 2),
        LocalPoint(24, 2),
        LocalPoint(24, 8),
        LocalPoint(14, 8),
      ],
    );
    expect(state.spaces.length, 2);

    // 更新空间（名称/类型/边界）与过期版本冲突
    final staleSpace = space1;
    final renamed = await state.updateSpace(
      space1,
      name: '101 实验室',
      spaceType: 'office',
      ring: const [
        LocalPoint(2, 2),
        LocalPoint(12, 2),
        LocalPoint(12, 10),
        LocalPoint(2, 10),
      ],
    );
    expect(renamed.version, 2);
    expect(renamed.name, '101 实验室');
    expect(spaceTypeOf(renamed), 'office');
    expect(spaceAreaOf(renamed), closeTo(80, 0.01));
    await expectLater(
      state.updateSpace(staleSpace, name: '过期名称'),
      throwsA(
        isA<ApiException>().having(
          (error) => error.code,
          'code',
          'OBJECT_VERSION_CONFLICT',
        ),
      ),
    );
    final refreshed = state.spaces.firstWhere((s) => s.id == space1.id);
    expect(refreshed.name, '101 实验室');
    expect(refreshed.version, 2);

    // 放置门（入口）与更新门
    final door = await state.createDoor(
      name: '101 门',
      point: const LocalPoint(13, 5),
      spaceAId: refreshed.id,
      spaceBId: space2.id,
      isEntrance: true,
      openingStatus: 'open',
    );
    expect(state.doors.length, 1);
    expect(doorIsEntranceOf(door), isTrue);
    expect(doorOpeningStatusOf(door), 'open');
    expect(doorSpaceAIdOf(door), refreshed.id);
    expect(doorSpaceBIdOf(door), space2.id);
    final updatedDoor = await state.updateDoor(
      door,
      name: '101 入口',
      point: const LocalPoint(13.2, 5.1),
      spaceAId: refreshed.id,
      spaceBId: null,
      isEntrance: true,
      openingStatus: 'closed',
    );
    expect(updatedDoor.version, 2);
    expect(updatedDoor.name, '101 入口');
    expect(doorSpaceBIdOf(updatedDoor), isNull);
    expect(doorOpeningStatusOf(updatedDoor), 'closed');
    expect(localPointFromGeometry(updatedDoor.localGeometry), const LocalPoint(13.2, 5.1));

    // 同层连接：创建/重复校验/切换开关/删除
    final connection = await state.createConnection(
      spaceAId: refreshed.id,
      spaceBId: space2.id,
      connectionType: 'passage',
      isOpen: true,
    );
    expect(state.connections.length, 1);
    expect(connection.connectionType, 'passage');
    await expectLater(
      state.createConnection(
        spaceAId: refreshed.id,
        spaceBId: space2.id,
      ),
      throwsA(
        isA<ApiException>().having(
          (error) => error.code,
          'code',
          'VALIDATION_ERROR',
        ),
      ),
    );
    final closed = await state.updateConnection(connection, isOpen: false);
    expect(closed.isOpen, isFalse);
    expect(state.connections.single.isOpen, isFalse);
    await state.deleteConnection(connection.id);
    expect(state.connections, isEmpty);

    // 锚定校准：控制点对 / 仿射 + 任务轮询完成刷新
    final anchorResult = await state.setFloorAnchor(
      state.activeFloor!,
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
    expect(asInt(anchorResult['updated']), greaterThanOrEqualTo(2));
    final anchored = state.activeFloor!;
    expect(asDouble(anchored.anchor['a']), closeTo(0.001, 1e-9));
    expect(asDouble(anchored.anchor['c']), closeTo(121.4, 1e-9));
    expect(anchored.version, greaterThan(1));
    expect(state.anchorTaskStatus, isNull);
    expect(backend.requests.any((r) => r.url.path.startsWith('/api/v1/tasks/')), isTrue);

    final affineResult = await state.setFloorAnchor(
      state.activeFloor!,
      affine: const {
        'a': 0.001,
        'b': 0.0,
        'c': 121.4,
        'd': 0.0,
        'e': 0.001,
        'f': 31.2,
      },
    );
    expect(asInt(affineResult['updated']), greaterThanOrEqualTo(2));
    expect(asDouble(state.activeFloor!.anchor['e']), closeTo(0.001, 1e-9));
    expect(asDouble(state.activeFloor!.anchor['f']), closeTo(31.2, 1e-9));

    // 跨层连接器：排序落点、创建、更新、冲突、删除
    final connector = await state.createConnector(
      name: '东侧电梯',
      connectorType: 'elevator',
      positions: const [
        ConnectorPosition(levelIndex: 2, x: 20, y: 15),
        ConnectorPosition(levelIndex: 1, x: 20, y: 15),
      ],
      accessible: true,
    );
    expect(connector.floorIds, [1, 2]);
    expect(connector.positions.first.levelIndex, 1);
    expect(connector.positions.first.levelIndex, 1);
    expect(state.connectors.length, 1);
    final connectorPost = backend.requests.lastWhere(
      (request) =>
          request.method == 'POST' &&
          request.url.path == '/api/v1/buildings/${building.id}/connectors',
    );
    final connectorBody = jsonDecode(connectorPost.body) as Map<String, dynamic>;
    expect(connectorBody['floor_ids'], [1, 2]);
    expect(connectorBody['name'], '东侧电梯');

    final updatedConnector = await state.updateConnector(
      connector,
      isOpen: false,
      accessible: false,
      positions: const [
        ConnectorPosition(levelIndex: 1, x: 5, y: 6),
        ConnectorPosition(levelIndex: 2, x: 7, y: 8),
      ],
    );
    expect(updatedConnector.version, 2);
    expect(updatedConnector.isOpen, isFalse);
    expect(updatedConnector.accessible, isFalse);
    expect(updatedConnector.positions.last.x, 7);
    await expectLater(
      state.updateConnector(connector, isOpen: true),
      throwsA(
        isA<ApiException>().having(
          (error) => error.code,
          'code',
          'OBJECT_VERSION_CONFLICT',
        ),
      ),
    );
    expect(state.connectors.single.version, 2);

    // 删除楼层守卫：有对象时 422
    await expectLater(
      state.deleteFloor(state.floors.firstWhere((f) => f.id == floor1.id)),
      throwsA(
        isA<ApiException>().having(
          (error) => error.code,
          'code',
          'VALIDATION_ERROR',
        ),
      ),
    );

    // 清空楼层内对象与连接器后楼层可删
    final doorNow = state.doors.single;
    await state.deleteObject(doorNow);
    expect(state.doors, isEmpty);
    for (final space in List.of(state.spaces)) {
      await state.deleteObject(space);
    }
    expect(state.spaces, isEmpty);
    await state.deleteConnector(state.connectors.single);
    expect(state.connectors, isEmpty);
    await state.deleteFloor(state.floors.firstWhere((f) => f.id == floor1.id));
    expect(state.floors.skip(1).any((f) => f.id == floor1.id), isFalse);
    expect(state.activeFloorId, floor2.id);

    // 关闭建筑回到列表
    state.closeBuilding();
    expect(state.building, isNull);
    expect(state.floors, isEmpty);
  });
}
