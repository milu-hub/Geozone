import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';

import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/local_projection.dart';
import 'package:geozone_frontend/models/indoor.dart';
import 'package:geozone_frontend/models/json_utils.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/object_type.dart';

/// 室内编辑器状态：建筑/楼层/锚定/空间/门/同层连接/跨层连接器的数据与接口编排。
class IndoorEditorState extends ChangeNotifier {
  IndoorEditorState({
    required this.api,
    required this.projectId,
    required this.typeCodeOf,
    this.anchorPollInterval = const Duration(milliseconds: 500),
    this.anchorMaxAttempts = 60,
  });

  final ApiClient api;
  final String projectId;
  final String? Function(String objectTypeId) typeCodeOf;
  final Duration anchorPollInterval;
  final int anchorMaxAttempts;

  List<BuildingInfo> buildings = <BuildingInfo>[];
  BuildingInfo? building;
  List<FloorInfo> floors = <FloorInfo>[];
  String? activeFloorId;
  List<MapObject> floorObjects = <MapObject>[];
  List<ConnectionInfo> connections = <ConnectionInfo>[];
  List<ConnectorInfo> connectors = <ConnectorInfo>[];
  List<ObjectType> projectTypes = <ObjectType>[];

  // ---- 楼层参考底图（P1 上传校准）----
  ui.Image? baseMapImage;
  Uint8List? baseMapBytes;
  bool baseMapLoading = false;
  String? baseMapError;
  String? _baseMapAttachmentId;
  int _baseMapLoadToken = 0;

  bool loading = false;
  bool loadingFloor = false;
  String? errorMessage;
  String? anchorTaskStatus;

  FloorInfo? get activeFloor {
    for (final floor in floors) {
      if (floor.id == activeFloorId) {
        return floor;
      }
    }
    return null;
  }

  static const Set<String> _platformIndoorCodes = <String>{
    'space',
    'door',
    'connector',
    'building',
    'building_entrance',
  };

  List<MapObject> get spaces => floorObjects
      .where((object) => typeCodeOf(object.objectTypeId) == 'space')
      .toList();

  List<MapObject> get customObjects => floorObjects
      .where(
        (object) => !_platformIndoorCodes.contains(typeCodeOf(object.objectTypeId)),
      )
      .toList();

  List<MapObject> get doors => floorObjects
      .where((object) => typeCodeOf(object.objectTypeId) == 'door')
      .toList();

  BaseMapPlacement? get activeBaseMapPlacement {
    final floor = activeFloor;
    if (floor == null) {
      return null;
    }
    final persisted = floor.baseMapPlacement;
    if (persisted != null) {
      return persisted;
    }
    final image = baseMapImage;
    if (image == null) {
      return null;
    }
    return BaseMapPlacement.fit(
      planeWidthM: floor.planeWidthM,
      planeHeightM: floor.planeHeightM,
      imageWidthPx: image.width,
      imageHeightPx: image.height,
    );
  }

  @override
  void dispose() {
    _clearBaseMap();
    super.dispose();
  }

  void _clearBaseMap() {
    _baseMapLoadToken++;
    final previous = baseMapImage;
    baseMapImage = null;
    baseMapBytes = null;
    _baseMapAttachmentId = null;
    baseMapError = null;
    baseMapLoading = false;
    previous?.dispose();
  }

  Future<ui.Image> _decodeImage(Uint8List bytes) async {
    final codec = await ui.instantiateImageCodec(bytes);
    try {
      final frame = await codec.getNextFrame();
      return frame.image;
    } finally {
      codec.dispose();
    }
  }

  Future<void> _loadBaseMapForFloor(String floorId) async {
    FloorInfo? floor;
    for (final item in floors) {
      if (item.id == floorId) {
        floor = item;
        break;
      }
    }
    final attachmentId = floor?.baseAttachmentId;
    if (attachmentId == null || attachmentId.isEmpty) {
      _clearBaseMap();
      return;
    }
    if (_baseMapAttachmentId == attachmentId && baseMapImage != null) {
      return;
    }
    final token = ++_baseMapLoadToken;
    baseMapLoading = true;
    baseMapError = null;
    notifyListeners();
    try {
      final data = asMap(await api.get('/api/v1/attachments/$attachmentId/url'));
      final url = asString(data['download_url']);
      final bytes = await api.fetchBytes(url);
      final image = await _decodeImage(bytes);
      if (token != _baseMapLoadToken || activeFloorId != floorId) {
        image.dispose();
        return;
      }
      final previous = baseMapImage;
      baseMapImage = image;
      baseMapBytes = bytes;
      _baseMapAttachmentId = attachmentId;
      baseMapError = null;
      previous?.dispose();
    } catch (error) {
      if (token == _baseMapLoadToken && activeFloorId == floorId) {
        final previous = baseMapImage;
        baseMapImage = null;
        baseMapBytes = null;
        _baseMapAttachmentId = null;
        baseMapError = friendlyError(error);
        previous?.dispose();
      }
    } finally {
      if (token == _baseMapLoadToken) {
        baseMapLoading = false;
        notifyListeners();
      }
    }
  }

  String? get activeFloorConnectionHint {
    final floor = activeFloor;
    if (floor == null) {
      return null;
    }
    final anchor = floor.anchor;
    if (anchor['a'] == null) {
      return '未设置锚定';
    }
    final c = asDouble(anchor['c']);
    final f = asDouble(anchor['f']);
    return '锚定原点 (${c.toStringAsFixed(5)}, ${f.toStringAsFixed(5)})';
  }

  // ---- 建筑 ----

  Future<void> loadBuildings() async {
    loading = true;
    errorMessage = null;
    notifyListeners();
    try {
      final data = await api.get(
        '/api/v1/projects/$projectId/objects',
        query: const {'type': 'building', 'page': '1', 'page_size': '100'},
      );
      final items = asMap(data)['items'];
      buildings = items is List
          ? items.map((item) => BuildingInfo.fromJson(asMap(item))).toList()
          : <BuildingInfo>[];
    } catch (error) {
      errorMessage = friendlyError(error);
      rethrow;
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<BuildingInfo> createBuilding({
    required String name,
    String? buildingType,
    String? address,
    String? description,
    double? lat,
    double? lng,
  }) async {
    final body = <String, dynamic>{'name': name.trim()};
    if (buildingType != null && buildingType.trim().isNotEmpty) {
      body['building_type'] = buildingType.trim();
    }
    if (address != null && address.trim().isNotEmpty) {
      body['address'] = address.trim();
    }
    if (description != null && description.trim().isNotEmpty) {
      body['description'] = description.trim();
    }
    if (lat != null && lng != null) {
      body['geometry'] = <String, dynamic>{
        'type': 'Point',
        'coordinates': [lng, lat],
      };
    }
    final data = await api.post(
      '/api/v1/projects/$projectId/buildings',
      body: body,
    );
    final created = BuildingInfo.fromJson(asMap(data));
    await loadBuildings();
    await openBuilding(created.id);
    return building ?? created;
  }

  Future<void> openBuilding(String buildingId) async {
    loading = true;
    errorMessage = null;
    notifyListeners();
    try {
      await _loadBuildingInternal(buildingId);
    } catch (error) {
      errorMessage = friendlyError(error);
      rethrow;
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<void> reloadBuilding() async {
    final buildingId = building?.id;
    if (buildingId == null) {
      await loadBuildings();
      return;
    }
    loading = true;
    errorMessage = null;
    notifyListeners();
    try {
      await _loadBuildingInternal(buildingId, keepActive: true);
    } catch (error) {
      errorMessage = friendlyError(error);
      rethrow;
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  void closeBuilding() {
    building = null;
    floors = <FloorInfo>[];
    activeFloorId = null;
    floorObjects = <MapObject>[];
    connections = <ConnectionInfo>[];
    connectors = <ConnectorInfo>[];
    anchorTaskStatus = null;
    _clearBaseMap();
    notifyListeners();
  }

  Future<void> _loadBuildingInternal(
    String buildingId, {
    String? preferredFloorId,
    bool keepActive = false,
  }) async {
    final data = asMap(await api.get('/api/v1/buildings/$buildingId'));
    final detail = BuildingInfo.fromJson(data);
    final rawConnectors = await api.get(
      '/api/v1/buildings/$buildingId/connectors',
    );
    final loadedConnectors = rawConnectors is List
        ? rawConnectors
              .map((item) => ConnectorInfo.fromJson(asMap(item)))
              .toList()
        : <ConnectorInfo>[];
    building = detail;
    floors = detail.floors;
    connectors = loadedConnectors;
    if (projectTypes.isEmpty) {
      await loadProjectTypes();
    }

    String? nextFloorId = preferredFloorId;
    if (nextFloorId == null &&
        keepActive &&
        activeFloorId != null &&
        floors.any((floor) => floor.id == activeFloorId)) {
      nextFloorId = activeFloorId;
    }
    if (nextFloorId == null) {
      FloorInfo? preferred;
      for (final floor in floors) {
        if (floor.levelIndex == 1) {
          preferred = floor;
          break;
        }
      }
      if (preferred == null) {
        for (final floor in floors) {
          if (floor.levelIndex == 0) {
            preferred = floor;
            break;
          }
        }
      }
      preferred ??= floors.isNotEmpty ? floors.first : null;
      nextFloorId = preferred?.id;
    }
    activeFloorId = nextFloorId;
    if (nextFloorId == null) {
      floorObjects = <MapObject>[];
      connections = <ConnectionInfo>[];
      _clearBaseMap();
      return;
    }
    await _loadFloorInternal(nextFloorId);
  }

  // ---- 楼层 ----

  Future<void> selectFloor(String floorId) async {
    activeFloorId = floorId;
    loadingFloor = true;
    notifyListeners();
    try {
      await _loadFloorInternal(floorId);
    } catch (error) {
      errorMessage = friendlyError(error);
      rethrow;
    } finally {
      loadingFloor = false;
      notifyListeners();
    }
  }

  Future<void> reloadFloor() async {
    final floorId = activeFloorId;
    if (floorId == null) {
      return;
    }
    try {
      await _loadFloorInternal(floorId);
    } catch (error) {
      errorMessage = friendlyError(error);
      rethrow;
    }
    notifyListeners();
  }

  Future<void> _loadFloorInternal(String floorId) async {
    final objects = await _fetchFloorObjects(floorId);
    final rawConnections = await api.get('/api/v1/floors/$floorId/connections');
    if (activeFloorId != floorId) {
      return;
    }
    floorObjects = objects;
    connections = rawConnections is List
        ? rawConnections
              .map((item) => ConnectionInfo.fromJson(asMap(item)))
              .toList()
        : <ConnectionInfo>[];
    await _loadBaseMapForFloor(floorId);
  }

  Future<List<MapObject>> _fetchFloorObjects(String floorId) async {
    const pageSize = 100;
    final result = <MapObject>[];
    for (var page = 1; page <= 20; page++) {
      final data = await api.get(
        '/api/v1/projects/$projectId/objects',
        query: {
          'floor_id': floorId,
          'page': '$page',
          'page_size': '$pageSize',
        },
      );
      final map = asMap(data);
      final items = map['items'];
      if (items is! List || items.isEmpty) {
        break;
      }
      result.addAll(items.map((item) => MapObject.fromJson(asMap(item))));
      final total = asInt(map['total'], fallback: result.length);
      if (result.length >= total) {
        break;
      }
    }
    return result;
  }

  Future<FloorInfo> createFloor({
    required String name,
    required int levelIndex,
    double? planeWidthM,
    double? planeHeightM,
    double? heightM,
  }) async {
    final current = building;
    if (current == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先打开一个建筑',
      );
    }
    final body = <String, dynamic>{
      'name': name.trim(),
      'level_index': levelIndex,
    };
    if (planeWidthM != null && planeHeightM != null) {
      body['plane_size'] = <String, dynamic>{
        'width_m': planeWidthM,
        'height_m': planeHeightM,
      };
    }
    if (heightM != null) {
      body['height_m'] = heightM;
    }
    final data = await api.post(
      '/api/v1/buildings/${current.id}/floors',
      body: body,
    );
    final created = FloorInfo.fromJson(asMap(data));
    loading = true;
    notifyListeners();
    try {
      await _loadBuildingInternal(current.id, preferredFloorId: created.id);
    } finally {
      loading = false;
      notifyListeners();
    }
    return created;
  }

  Future<FloorInfo> updateFloor(
    FloorInfo floor, {
    String? name,
    int? levelIndex,
    double? planeWidthM,
    double? planeHeightM,
    double? heightM,
  }) async {
    final body = <String, dynamic>{'expected_version': floor.version};
    if (name != null) {
      body['name'] = name.trim();
    }
    if (levelIndex != null) {
      body['level_index'] = levelIndex;
    }
    if (planeWidthM != null && planeHeightM != null) {
      final baseMap = floor.baseMapPlacement;
      body['plane_size'] = <String, dynamic>{
        'width_m': planeWidthM,
        'height_m': planeHeightM,
        if (baseMap != null) 'base_map': baseMap.toJson(),
      };
    }
    if (heightM != null) {
      body['height_m'] = heightM;
    }
    try {
      final data = await api.patch('/api/v1/floors/${floor.id}', body: body);
      final updated = FloorInfo.fromJson(asMap(data));
      await reloadBuilding();
      return updated;
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await reloadBuilding();
      }
      rethrow;
    }
  }

  Future<void> deleteFloor(FloorInfo floor) async {
    try {
      await api.delete('/api/v1/floors/${floor.id}');
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await reloadBuilding();
      }
      rethrow;
    }
    if (activeFloorId == floor.id) {
      activeFloorId = null;
    }
    final buildingId = building?.id;
    if (buildingId != null) {
      loading = true;
      notifyListeners();
      try {
        await _loadBuildingInternal(buildingId, keepActive: true);
      } finally {
        loading = false;
        notifyListeners();
      }
    }
  }

  /// 锚定校准：提交后轮询任务状态直至完成/失败，并刷新楼层与对象派生几何。
  Future<Map<String, dynamic>> setFloorAnchor(
    FloorInfo floor, {
    List<Map<String, dynamic>>? controlPoints,
    Map<String, dynamic>? affine,
  }) async {
    final body = <String, dynamic>{};
    if (controlPoints != null) {
      body['control_points'] = controlPoints;
    }
    if (affine != null) {
      body['affine'] = affine;
    }
    final accepted = asMap(
      await api.put('/api/v1/floors/${floor.id}/anchor', body: body),
    );
    final taskId = asString(accepted['task_id']);
    if (taskId.isEmpty) {
      throw const ApiException(
        statusCode: 500,
        code: 'TASK_FAILED',
        message: '锚定任务创建失败',
      );
    }
    anchorTaskStatus = 'pending';
    notifyListeners();
    Map<String, dynamic> result = <String, dynamic>{};
    try {
      for (var attempt = 0; attempt < anchorMaxAttempts; attempt++) {
        if (anchorPollInterval > Duration.zero) {
          await Future<void>.delayed(anchorPollInterval);
        }
        final task = asMap(await api.get('/api/v1/tasks/$taskId'));
        final status = asString(task['status'], fallback: 'pending');
        anchorTaskStatus = status;
        notifyListeners();
        if (status == 'done') {
          final raw = task['result'];
          result = raw is Map
              ? Map<String, dynamic>.from(raw)
              : <String, dynamic>{};
          break;
        }
        if (status == 'failed') {
          final error = task['error'];
          final message = error is Map
              ? asString(error['message'], fallback: '锚定重算失败')
              : (error == null ? '锚定重算失败' : error.toString());
          throw ApiException(
            statusCode: 422,
            code: 'TASK_FAILED',
            message: message,
          );
        }
        if (attempt == anchorMaxAttempts - 1) {
          throw const ApiException(
            statusCode: 504,
            code: 'TASK_TIMEOUT',
            message: '锚定重算任务超时，请稍后刷新查看',
          );
        }
      }
      final buildingId = building?.id;
      if (buildingId != null) {
        await _loadBuildingInternal(buildingId, preferredFloorId: floor.id);
      }
      return result;
    } finally {
      anchorTaskStatus = null;
      notifyListeners();
    }
  }

  // ---- 楼层底图（P1 上传与校准）----

  Future<FloorInfo> _reloadAfterFloorMutation(FloorInfo floor) async {
    final current = building;
    if (current != null) {
      await _loadBuildingInternal(current.id, preferredFloorId: floor.id);
      notifyListeners();
    }
    for (final item in floors) {
      if (item.id == floor.id) {
        return item;
      }
    }
    return floor;
  }

  Future<void> _reloadOnConflict(ApiException error) async {
    if (error.code != 'OBJECT_VERSION_CONFLICT') {
      return;
    }
    try {
      await reloadBuilding();
    } catch (_) {
      // 冲突后刷新失败不覆盖原始错误
    }
  }

  /// 上传并绑定楼层参考底图：presign → 直传 → confirm → 绑定并写入默认校准。
  Future<FloorInfo> uploadFloorPlan(
    FloorInfo floor, {
    required Uint8List bytes,
    required String filename,
    required String mime,
  }) async {
    ui.Image decoded;
    try {
      decoded = await _decodeImage(bytes);
    } catch (_) {
      throw const ApiException(
        statusCode: 422,
        code: 'IMAGE_INVALID',
        message: '无法解析底图图片，请选择 JPG / PNG / WebP 图片',
      );
    }
    final imageWidth = decoded.width;
    final imageHeight = decoded.height;
    decoded.dispose();

    final presign = asMap(
      await api.post(
        '/api/v1/attachments/presign',
        body: <String, dynamic>{
          'kind': 'floor_plan',
          'filename': filename,
          'mime': mime,
          'size_bytes': bytes.length,
        },
      ),
    );
    final attachmentId = asString(presign['attachment_id']);
    final uploadUrl = asString(presign['upload_url']);
    if (attachmentId.isEmpty || uploadUrl.isEmpty) {
      throw const ApiException(
        statusCode: 502,
        code: 'PRESIGN_FAILED',
        message: '获取底图上传地址失败',
      );
    }
    await api.uploadToPresignedUrl(uploadUrl, bytes, contentType: mime);
    await api.post('/api/v1/attachments/$attachmentId/confirm');

    final placement = BaseMapPlacement.fit(
      planeWidthM: floor.planeWidthM,
      planeHeightM: floor.planeHeightM,
      imageWidthPx: imageWidth,
      imageHeightPx: imageHeight,
    );
    final planeWidth = floor.planeWidthM ?? placement.widthM;
    final planeHeight = floor.planeHeightM ?? placement.heightM;
    try {
      await api.patch(
        '/api/v1/floors/${floor.id}',
        body: <String, dynamic>{
          'expected_version': floor.version,
          'base_attachment_id': attachmentId,
          'plane_size': <String, dynamic>{
            'width_m': planeWidth,
            'height_m': planeHeight,
            'base_map': placement.toJson(),
          },
        },
      );
    } on ApiException catch (error) {
      await _reloadOnConflict(error);
      rethrow;
    }
    return _reloadAfterFloorMutation(floor);
  }

  /// 保存底图校准摆放（比例/旋转/位置，写入 floors.plane_size.base_map）。
  Future<FloorInfo> updateFloorBaseMap(
    FloorInfo floor,
    BaseMapPlacement placement,
  ) async {
    final planeWidth = floor.planeWidthM ?? placement.widthM;
    final planeHeight = floor.planeHeightM ?? placement.heightM;
    try {
      await api.patch(
        '/api/v1/floors/${floor.id}',
        body: <String, dynamic>{
          'expected_version': floor.version,
          'plane_size': <String, dynamic>{
            'width_m': planeWidth,
            'height_m': planeHeight,
            'base_map': placement.toJson(),
          },
        },
      );
    } on ApiException catch (error) {
      await _reloadOnConflict(error);
      rethrow;
    }
    return _reloadAfterFloorMutation(floor);
  }

  /// 移除楼层底图绑定与校准摆放（保留楼层平面尺寸）。
  Future<FloorInfo> removeFloorPlan(FloorInfo floor) async {
    final body = <String, dynamic>{
      'expected_version': floor.version,
      'base_attachment_id': null,
    };
    if (floor.planeWidthM != null && floor.planeHeightM != null) {
      body['plane_size'] = <String, dynamic>{
        'width_m': floor.planeWidthM,
        'height_m': floor.planeHeightM,
      };
    }
    try {
      await api.patch('/api/v1/floors/${floor.id}', body: body);
    } on ApiException catch (error) {
      await _reloadOnConflict(error);
      rethrow;
    }
    return _reloadAfterFloorMutation(floor);
  }

  // ---- 自定义室内对象与区域（P1，走 8.2 通用对象）----

  Future<void> loadProjectTypes() async {
    final data = await api.get('/api/v1/projects/$projectId/object-types');
    projectTypes = data is List
        ? data.map((item) => ObjectType.fromJson(asMap(item))).toList()
        : <ObjectType>[];
    notifyListeners();
  }

  Future<ObjectType> createObjectType({
    required String code,
    required String name,
    required String geometryKind,
  }) async {
    final data = await api.post(
      '/api/v1/projects/$projectId/object-types',
      body: <String, dynamic>{
        'code': code.trim(),
        'name': name.trim(),
        'geometry_kind': geometryKind,
        'attributes': <Object>[],
      },
    );
    final created = ObjectType.fromJson(asMap(data));
    await loadProjectTypes();
    return created;
  }

  ObjectType? objectTypeById(String typeId) {
    for (final type in projectTypes) {
      if (type.id == typeId) {
        return type;
      }
    }
    return null;
  }

  String? customTypeName(String objectTypeId) {
    return objectTypeById(objectTypeId)?.name;
  }

  /// 几何类型（point/line/polygon），`any` 按面处理。
  String geometryKindOf(String objectTypeId) {
    final kind = objectTypeById(objectTypeId)?.geometryKind;
    if (kind == 'point' || kind == 'line') {
      return kind!;
    }
    return 'polygon';
  }

  Future<MapObject> createCustomObject({
    required String objectTypeId,
    required String name,
    String? description,
    required Map<String, dynamic> localGeometry,
  }) async {
    final floorId = activeFloorId;
    if (floorId == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先选择楼层',
      );
    }
    final body = <String, dynamic>{
      'object_type_id': objectTypeId,
      'name': name.trim(),
      'floor_id': floorId,
      'local_geometry': localGeometry,
    };
    if (description != null && description.trim().isNotEmpty) {
      body['description'] = description.trim();
    }
    final data = await api.post(
      '/api/v1/projects/$projectId/objects',
      body: body,
    );
    final created = MapObject.fromJson(asMap(data));
    await reloadFloor();
    return _preferLoaded(created);
  }

  Future<MapObject> updateCustomObjectAttrs(
    MapObject object, {
    String? name,
    String? description,
  }) async {
    final body = <String, dynamic>{'expected_version': object.version};
    if (name != null) {
      body['name'] = name.trim();
    }
    if (description != null) {
      body['description'] = description.trim();
    }
    try {
      final data = await api.patch('/api/v1/objects/${object.id}', body: body);
      final updated = MapObject.fromJson(asMap(data));
      await reloadFloor();
      return _preferLoaded(updated);
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await reloadFloor();
      }
      rethrow;
    }
  }

  Future<MapObject> updateCustomObjectGeometry(
    MapObject object,
    Map<String, dynamic> localGeometry,
  ) async {
    final body = <String, dynamic>{
      'expected_version': object.version,
      'local_geometry': localGeometry,
    };
    try {
      final data = await api.patch('/api/v1/objects/${object.id}', body: body);
      final updated = MapObject.fromJson(asMap(data));
      await reloadFloor();
      return _preferLoaded(updated);
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await reloadFloor();
      }
      rethrow;
    }
  }

  // ---- 空间 ----

  Future<MapObject> createSpace({
    required String name,
    required String spaceType,
    required List<LocalPoint> ring,
  }) async {
    final floorId = activeFloorId;
    if (floorId == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先选择楼层',
      );
    }
    final data = await api.post(
      '/api/v1/floors/$floorId/spaces',
      body: <String, dynamic>{
        'name': name.trim(),
        'space_type': spaceType.trim(),
        'local_geometry': polygonGeometryFromRing(ring),
      },
    );
    final created = MapObject.fromJson(asMap(data));
    await reloadFloor();
    return _preferLoaded(created);
  }

  Future<MapObject> updateSpace(
    MapObject space, {
    String? name,
    String? spaceType,
    List<LocalPoint>? ring,
  }) async {
    final body = <String, dynamic>{'expected_version': space.version};
    if (name != null) {
      body['name'] = name.trim();
    }
    if (spaceType != null) {
      body['space_type'] = spaceType.trim();
    }
    if (ring != null) {
      body['local_geometry'] = polygonGeometryFromRing(ring);
    }
    try {
      final data = await api.patch('/api/v1/spaces/${space.id}', body: body);
      final updated = MapObject.fromJson(asMap(data));
      await reloadFloor();
      return _preferLoaded(updated);
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await reloadFloor();
      }
      rethrow;
    }
  }

  // ---- 门 ----

  Future<MapObject> createDoor({
    String? name,
    required LocalPoint point,
    String? spaceAId,
    String? spaceBId,
    bool isEntrance = false,
    String openingStatus = 'unknown',
  }) async {
    final floorId = activeFloorId;
    if (floorId == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先选择楼层',
      );
    }
    final body = <String, dynamic>{
      'local_geometry': pointGeometry(point),
      'is_entrance': isEntrance,
      'opening_status': openingStatus,
    };
    if (name != null && name.trim().isNotEmpty) {
      body['name'] = name.trim();
    }
    if (spaceAId != null) {
      body['space_a_id'] = spaceAId;
    }
    if (spaceBId != null) {
      body['space_b_id'] = spaceBId;
    }
    final data = await api.post('/api/v1/floors/$floorId/doors', body: body);
    final created = MapObject.fromJson(asMap(data));
    await reloadFloor();
    return _preferLoaded(created);
  }

  Future<MapObject> updateDoor(
    MapObject door, {
    String? name,
    LocalPoint? point,
    String? spaceAId,
    String? spaceBId,
    required bool isEntrance,
    required String openingStatus,
  }) async {
    final body = <String, dynamic>{
      'expected_version': door.version,
      if (name != null) 'name': name.trim(),
      if (point != null) 'local_geometry': pointGeometry(point),
      'professional': <String, dynamic>{
        'door': <String, dynamic>{
          'space_a_id': spaceAId,
          'space_b_id': spaceBId,
          'is_entrance': isEntrance,
          'opening_status': openingStatus,
        },
      },
    };
    try {
      final data = await api.patch('/api/v1/objects/${door.id}', body: body);
      final updated = MapObject.fromJson(asMap(data));
      await reloadFloor();
      return _preferLoaded(updated);
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await reloadFloor();
      }
      rethrow;
    }
  }

  Future<void> deleteObject(MapObject object) async {
    await api.delete('/api/v1/objects/${object.id}');
    await reloadFloor();
  }

  // ---- 同层连接 ----

  Future<ConnectionInfo> createConnection({
    required String spaceAId,
    required String spaceBId,
    String connectionType = 'walkable',
    bool isOpen = true,
  }) async {
    final floorId = activeFloorId;
    if (floorId == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先选择楼层',
      );
    }
    final data = await api.post(
      '/api/v1/floors/$floorId/connections',
      body: <String, dynamic>{
        'space_a_id': spaceAId,
        'space_b_id': spaceBId,
        'connection_type': connectionType,
        'is_open': isOpen,
      },
    );
    final created = ConnectionInfo.fromJson(asMap(data));
    await _reloadConnectionsOnly();
    notifyListeners();
    return created;
  }

  Future<ConnectionInfo> updateConnection(
    ConnectionInfo connection, {
    required bool isOpen,
  }) async {
    final data = await api.patch(
      '/api/v1/connections/${connection.id}',
      body: <String, dynamic>{'is_open': isOpen},
    );
    final updated = ConnectionInfo.fromJson(asMap(data));
    connections = connections
        .map((item) => item.id == updated.id ? updated : item)
        .toList();
    notifyListeners();
    return updated;
  }

  Future<void> deleteConnection(String connectionId) async {
    await api.delete('/api/v1/connections/$connectionId');
    await _reloadConnectionsOnly();
    notifyListeners();
  }

  Future<void> _reloadConnectionsOnly() async {
    final floorId = activeFloorId;
    if (floorId == null) {
      return;
    }
    final raw = await api.get('/api/v1/floors/$floorId/connections');
    if (activeFloorId != floorId) {
      return;
    }
    connections = raw is List
        ? raw.map((item) => ConnectionInfo.fromJson(asMap(item))).toList()
        : <ConnectionInfo>[];
  }

  // ---- 跨层连接器 ----

  List<ConnectorPosition> _sortedPositions(List<ConnectorPosition> positions) {
    final sorted = List<ConnectorPosition>.of(positions)
      ..sort((a, b) => a.levelIndex.compareTo(b.levelIndex));
    return sorted;
  }

  Future<ConnectorInfo> createConnector({
    String? name,
    required String connectorType,
    required List<ConnectorPosition> positions,
    bool bidirectional = true,
    bool isOpen = true,
    bool accessible = false,
    String verifiedStatus = 'unverified',
    String? accessRestriction,
  }) async {
    final current = building;
    if (current == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先打开一个建筑',
      );
    }
    final sorted = _sortedPositions(positions);
    final body = <String, dynamic>{
      'connector_type': connectorType,
      'floor_ids': sorted.map((position) => position.levelIndex).toList(),
      'positions': sorted.map((position) => position.toJson()).toList(),
      'bidirectional': bidirectional,
      'is_open': isOpen,
      'accessible': accessible,
      'verified_status': verifiedStatus,
    };
    if (name != null && name.trim().isNotEmpty) {
      body['name'] = name.trim();
    }
    if (accessRestriction != null && accessRestriction.trim().isNotEmpty) {
      body['access_restriction'] = accessRestriction.trim();
    }
    final data = await api.post(
      '/api/v1/buildings/${current.id}/connectors',
      body: body,
    );
    final created = ConnectorInfo.fromJson(asMap(data));
    await _reloadConnectors();
    notifyListeners();
    return created;
  }

  Future<ConnectorInfo> updateConnector(
    ConnectorInfo connector, {
    String? name,
    String? connectorType,
    List<ConnectorPosition>? positions,
    bool? bidirectional,
    bool? isOpen,
    bool? accessible,
    String? verifiedStatus,
    String? accessRestriction,
  }) async {
    final body = <String, dynamic>{'expected_version': connector.version};
    if (name != null) {
      body['name'] = name.trim();
    }
    if (connectorType != null) {
      body['connector_type'] = connectorType;
    }
    if (positions != null) {
      final sorted = _sortedPositions(positions);
      body['floor_ids'] = sorted.map((position) => position.levelIndex).toList();
      body['positions'] = sorted.map((position) => position.toJson()).toList();
    }
    if (bidirectional != null) {
      body['bidirectional'] = bidirectional;
    }
    if (isOpen != null) {
      body['is_open'] = isOpen;
    }
    if (accessible != null) {
      body['accessible'] = accessible;
    }
    if (verifiedStatus != null) {
      body['verified_status'] = verifiedStatus;
    }
    if (accessRestriction != null) {
      final trimmed = accessRestriction.trim();
      body['access_restriction'] = trimmed.isEmpty ? null : trimmed;
    }
    try {
      final data = await api.patch(
        '/api/v1/connectors/${connector.id}',
        body: body,
      );
      final updated = ConnectorInfo.fromJson(asMap(data));
      await _reloadConnectors();
      notifyListeners();
      return updated;
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await _reloadConnectors();
        notifyListeners();
      }
      rethrow;
    }
  }

  Future<void> deleteConnector(ConnectorInfo connector) async {
    await api.delete('/api/v1/objects/${connector.id}');
    await _reloadConnectors();
    notifyListeners();
  }

  Future<void> _reloadConnectors() async {
    final current = building;
    if (current == null) {
      return;
    }
    final raw = await api.get('/api/v1/buildings/${current.id}/connectors');
    connectors = raw is List
        ? raw.map((item) => ConnectorInfo.fromJson(asMap(item))).toList()
        : <ConnectorInfo>[];
  }

  MapObject _preferLoaded(MapObject fallback) {
    for (final object in floorObjects) {
      if (object.id == fallback.id) {
        return object;
      }
    }
    return fallback;
  }
}
