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
import 'test_png.dart';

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

  test('楼层底图上传/校准/移除（presign→直传→confirm→PATCH）与图片解码', () async {
    final backend = FakeBackend();
    final state = _buildState(backend);
    addTearDown(state.dispose);

    await state.loadBuildings();
    await state.createBuilding(name: '底图楼');
    final floor = await state.createFloor(
      name: '1F',
      levelIndex: 1,
      planeWidthM: 40,
      planeHeightM: 30,
    );
    expect(state.activeFloor?.baseAttachmentId, isNull);

    final png = testFloorPlanPngBytes;
    final bound = await state.uploadFloorPlan(
      floor,
      bytes: png,
      filename: 'plan.png',
      mime: 'image/png',
    );
    expect(bound.baseAttachmentId, isNotNull);
    expect(state.activeFloor?.baseAttachmentId, bound.baseAttachmentId);
    // 2:1 图片适配 40×30 平面：宽 40、高 20、中心 (20,15)
    final placement = state.activeBaseMapPlacement;
    expect(placement, isNotNull);
    expect(placement!.widthM, 40);
    expect(placement.heightM, 20);
    expect(placement.centerX, 20);
    expect(placement.centerY, 15);
    expect(placement.rotationDeg, 0);
    expect(state.baseMapImage, isNotNull);
    expect(state.baseMapImage!.width, 2);
    expect(state.baseMapImage!.height, 1);
    expect(state.baseMapBytes, orderedEquals(png));

    final presignReq = backend.requests.firstWhere(
      (r) => r.method == 'POST' && r.url.path == '/api/v1/attachments/presign',
    );
    final presignBody = jsonDecode(presignReq.body) as Map<String, dynamic>;
    expect(presignBody['kind'], 'floor_plan');
    expect(presignBody['filename'], 'plan.png');
    expect(presignBody['mime'], 'image/png');
    expect(presignBody['size_bytes'], png.length);
    expect(
      backend.requests.any(
        (r) => r.method == 'PUT' && r.url.host == 'upload.test',
      ),
      isTrue,
    );
    expect(
      backend.requests.any(
        (r) => r.method == 'POST' && r.url.path.endsWith('/confirm'),
      ),
      isTrue,
    );
    final patch = backend.requests.lastWhere(
      (r) => r.method == 'PATCH' && r.url.path == '/api/v1/floors/${floor.id}',
    );
    final patchBody = jsonDecode(patch.body) as Map<String, dynamic>;
    expect(patchBody['base_attachment_id'], bound.baseAttachmentId);
    final planeSize = patchBody['plane_size'] as Map<String, dynamic>;
    final baseMap = planeSize['base_map'] as Map<String, dynamic>;
    expect(planeSize['width_m'], 40.0);
    expect(planeSize['height_m'], 30.0);
    expect(baseMap['center_x_m'], 20.0);
    expect(baseMap['center_y_m'], 15.0);
    expect(baseMap['width_m'], 40.0);
    expect(baseMap['height_m'], 20.0);
    expect(baseMap['rotation_deg'], 0.0);

    // 校准：改比例/旋转/位置
    final updated = await state.updateFloorBaseMap(
      state.activeFloor!,
      const BaseMapPlacement(
        centerX: 18.5,
        centerY: 14.25,
        widthM: 30,
        heightM: 15,
        rotationDeg: 15,
      ),
    );
    expect(updated.baseMapPlacement?.rotationDeg, 15);
    expect(state.activeBaseMapPlacement?.widthM, 30);
    expect(state.activeBaseMapPlacement?.centerX, 18.5);
    expect(state.baseMapImage, isNotNull);

    // 编辑楼层其他字段时保留底图校准
    final renamed = await state.updateFloor(
      state.activeFloor!,
      name: '1F（改）',
      planeWidthM: 40,
      planeHeightM: 30,
    );
    expect(renamed.name, '1F（改）');
    expect(renamed.baseMapPlacement?.widthM, 30);

    // 乐观锁冲突：过期版本 → 409 并刷新
    await expectLater(
      state.updateFloorBaseMap(
        bound,
        const BaseMapPlacement(
          centerX: 0,
          centerY: 0,
          widthM: 10,
          heightM: 10,
        ),
      ),
      throwsA(
        isA<ApiException>().having(
          (error) => error.code,
          'code',
          'OBJECT_VERSION_CONFLICT',
        ),
      ),
    );
    expect(state.activeFloor?.version, renamed.version);

    // 移除：base_attachment_id null 且清理本地底图与摆放
    final removed = await state.removeFloorPlan(state.activeFloor!);
    expect(removed.baseAttachmentId, isNull);
    expect(removed.baseMapPlacement, isNull);
    expect(state.activeBaseMapPlacement, isNull);
    expect(state.baseMapImage, isNull);
    expect(state.baseMapBytes, isNull);
    final removePatch = backend.requests.lastWhere(
      (r) => r.method == 'PATCH' && r.url.path == '/api/v1/floors/${floor.id}',
    );
    final removeBody = jsonDecode(removePatch.body) as Map<String, dynamic>;
    expect(removeBody.containsKey('base_attachment_id'), isTrue);
    expect(removeBody['base_attachment_id'], isNull);
    final removePlane = removeBody['plane_size'] as Map<String, dynamic>;
    expect(removePlane.containsKey('base_map'), isFalse);
  });

  test('自定义室内对象/区域：类型创建→面/线绘制→属性/边界编辑→删除', () async {
    final backend = FakeBackend();
    final state = _buildState(backend);
    addTearDown(state.dispose);

    await state.loadBuildings();
    await state.createBuilding(name: '自定义楼');
    await state.createFloor(
      name: '1F',
      levelIndex: 1,
      planeWidthM: 40,
      planeHeightM: 30,
    );

    await state.loadProjectTypes();
    expect(state.projectTypes.length, 2);

    final zone = await state.createObjectType(
      code: 'zone',
      name: '区域',
      geometryKind: 'polygon',
    );
    expect(zone.geometryKind, 'polygon');
    expect(state.projectTypes.any((type) => type.id == zone.id), isTrue);

    final area = await state.createCustomObject(
      objectTypeId: zone.id,
      name: '消防分区',
      description: '东区消防分区',
      localGeometry: polygonGeometryFromRing(const [
        LocalPoint(2, 2),
        LocalPoint(12, 2),
        LocalPoint(12, 8),
        LocalPoint(2, 8),
      ]),
    );
    expect(area.floorId, state.activeFloorId);
    expect(state.customObjects.length, 1);
    expect(state.customObjects.single.name, '消防分区');
    expect(area.localGeometry?['type'], 'Polygon');

    final renamed = await state.updateCustomObjectAttrs(
      state.customObjects.single,
      name: '消防分区（改）',
      description: '更新描述',
    );
    expect(renamed.name, '消防分区（改）');
    expect(renamed.description, '更新描述');
    expect(renamed.version, 2);

    final moved = await state.updateCustomObjectGeometry(
      state.customObjects.single,
      polygonGeometryFromRing(const [
        LocalPoint(4, 4),
        LocalPoint(14, 4),
        LocalPoint(14, 10),
        LocalPoint(4, 10),
      ]),
    );
    expect(moved.version, 3);
    final ring = (moved.localGeometry?['coordinates'] as List).first as List;
    expect(ring.length, 5);
    expect(ring.first, ring.last);

    // 线对象
    final path = await state.createObjectType(
      code: 'path',
      name: '路径',
      geometryKind: 'line',
    );
    final line = await state.createCustomObject(
      objectTypeId: path.id,
      name: '巡检路线',
      localGeometry: lineStringGeometryFromPoints(const [
        LocalPoint(0, 0),
        LocalPoint(10, 10),
      ]),
    );
    expect(state.customObjects.length, 2);
    expect(line.localGeometry?['type'], 'LineString');

    // 乐观锁冲突：用过期版本更新
    await expectLater(
      state.updateCustomObjectGeometry(
        area,
        polygonGeometryFromRing(const [
          LocalPoint(1, 1),
          LocalPoint(2, 1),
          LocalPoint(2, 2),
        ]),
      ),
      throwsA(
        isA<ApiException>().having(
          (error) => error.code,
          'code',
          'OBJECT_VERSION_CONFLICT',
        ),
      ),
    );

    // 删除自定义对象
    await state.deleteObject(
      state.customObjects.firstWhere((object) => object.id == line.id),
    );
    expect(state.customObjects.length, 1);
    expect(state.customObjects.single.name, '消防分区（改）');
  });
}
