import 'package:geozone_frontend/models/json_utils.dart';
import 'package:geozone_frontend/models/map_object.dart';

/// 楼层（9.2~9.5）：本地坐标（米）通过 anchor 仿射映射到 WGS84。
class FloorInfo {
  const FloorInfo({
    required this.id,
    required this.buildingId,
    required this.name,
    required this.levelIndex,
    this.planeWidthM,
    this.planeHeightM,
    this.heightM,
    required this.anchor,
    this.baseAttachmentId,
    required this.version,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String buildingId;
  final String name;
  final int levelIndex;
  final double? planeWidthM;
  final double? planeHeightM;
  final double? heightM;
  final Map<String, dynamic> anchor;
  final String? baseAttachmentId;
  final int version;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get hasPlaneSize =>
      planeWidthM != null &&
      planeHeightM != null &&
      (planeWidthM ?? 0) > 0 &&
      (planeHeightM ?? 0) > 0;

  factory FloorInfo.fromJson(Map<String, dynamic> json) {
    final plane = asMapOrNull(json['plane_size']);
    return FloorInfo(
      id: asString(json['id']),
      buildingId: asString(json['building_id']),
      name: asString(json['name']),
      levelIndex: asInt(json['level_index']),
      planeWidthM: plane == null ? null : asDoubleOrNull(plane['width_m']),
      planeHeightM: plane == null ? null : asDoubleOrNull(plane['height_m']),
      heightM: asDoubleOrNull(json['height_m']),
      anchor: asMap(json['anchor']),
      baseAttachmentId: asStringOrNull(json['base_attachment_id']),
      version: asInt(json['version'], fallback: 1),
      createdAt: requireDateTime(json['created_at']),
      updatedAt: requireDateTime(json['updated_at']),
    );
  }
}

/// 建筑（9.1/9.2）：包装 MapObject + 建筑专业字段 + 楼层列表。
class BuildingInfo {
  const BuildingInfo({
    required this.object,
    this.buildingType,
    this.address,
    required this.floors,
  });

  final MapObject object;
  final String? buildingType;
  final String? address;
  final List<FloorInfo> floors;

  String get id => object.id;
  String get name => object.name;

  factory BuildingInfo.fromJson(Map<String, dynamic> json) {
    final object = MapObject.fromJson(json);
    final professional = object.professional;
    String? buildingType;
    String? address;
    if (professional != null && professional['building'] is Map) {
      final data = asMap(professional['building']);
      buildingType = asStringOrNull(data['building_type']);
      address = asStringOrNull(data['address']);
    }
    final rawFloors = json['floors'];
    return BuildingInfo(
      object: object,
      buildingType: buildingType,
      address: address,
      floors: rawFloors is List
          ? rawFloors.map((item) => FloorInfo.fromJson(asMap(item))).toList()
          : const <FloorInfo>[],
    );
  }

  BuildingInfo copyWithFloors(List<FloorInfo> nextFloors) {
    return BuildingInfo(
      object: object,
      buildingType: buildingType,
      address: address,
      floors: nextFloors,
    );
  }
}

/// 同层连接（10.4）：仅连接同一楼层内的两个空间。
class ConnectionInfo {
  const ConnectionInfo({
    required this.id,
    required this.floorId,
    required this.spaceAId,
    required this.spaceBId,
    required this.connectionType,
    required this.isOpen,
  });

  final String id;
  final String floorId;
  final String spaceAId;
  final String spaceBId;
  final String connectionType;
  final bool isOpen;

  factory ConnectionInfo.fromJson(Map<String, dynamic> json) {
    return ConnectionInfo(
      id: asString(json['id']),
      floorId: asString(json['floor_id']),
      spaceAId: asString(json['space_a_id']),
      spaceBId: asString(json['space_b_id']),
      connectionType: asString(json['connection_type'], fallback: 'walkable'),
      isOpen: asBool(json['is_open'], fallback: true),
    );
  }
}

/// 连接器落点（楼层本地坐标，10.5/10.6）。
class ConnectorPosition {
  const ConnectorPosition({
    required this.levelIndex,
    required this.x,
    required this.y,
  });

  final int levelIndex;
  final double x;
  final double y;

  factory ConnectorPosition.fromJson(Map<String, dynamic> json) {
    return ConnectorPosition(
      levelIndex: asInt(json['level_index']),
      x: asDouble(json['x']),
      y: asDouble(json['y']),
    );
  }

  Map<String, dynamic> toJson() {
    return <String, dynamic>{'level_index': levelIndex, 'x': x, 'y': y};
  }
}

/// 跨层连接器（10.5/10.6）：楼梯/电梯/扶梯/坡道。
class ConnectorInfo {
  const ConnectorInfo({
    required this.id,
    required this.buildingId,
    required this.name,
    required this.connectorType,
    required this.floorIds,
    required this.positions,
    required this.bidirectional,
    required this.isOpen,
    required this.accessible,
    this.accessRestriction,
    required this.verifiedStatus,
    required this.version,
  });

  final String id;
  final String buildingId;
  final String name;
  final String connectorType;
  final List<int> floorIds;
  final List<ConnectorPosition> positions;
  final bool bidirectional;
  final bool isOpen;
  final bool accessible;
  final String? accessRestriction;
  final String verifiedStatus;
  final int version;

  ConnectorPosition? positionAtLevel(int levelIndex) {
    for (final position in positions) {
      if (position.levelIndex == levelIndex) {
        return position;
      }
    }
    return null;
  }

  factory ConnectorInfo.fromJson(Map<String, dynamic> json) {
    final rawPositions = json['positions'];
    final positions = <ConnectorPosition>[];
    if (rawPositions is List) {
      for (final item in rawPositions) {
        if (item is Map) {
          positions.add(ConnectorPosition.fromJson(asMap(item)));
        }
      }
    }
    return ConnectorInfo(
      id: asString(json['id']),
      buildingId: asString(json['building_id']),
      name: asString(json['name']),
      connectorType: asString(json['connector_type'], fallback: 'stairs'),
      floorIds: _intList(json['floor_ids']),
      positions: positions,
      bidirectional: asBool(json['bidirectional'], fallback: true),
      isOpen: asBool(json['is_open'], fallback: true),
      accessible: asBool(json['accessible']),
      accessRestriction: asStringOrNull(json['access_restriction']),
      verifiedStatus: asString(json['verified_status'], fallback: 'unverified'),
      version: asInt(json['version'], fallback: 1),
    );
  }
}

List<int> _intList(Object? value) {
  if (value is! List) {
    return const <int>[];
  }
  final result = <int>[];
  for (final item in value) {
    if (item is num) {
      result.add(item.toInt());
    } else {
      final parsed = int.tryParse(item?.toString() ?? '');
      if (parsed != null) {
        result.add(parsed);
      }
    }
  }
  return result;
}

// ---- 室内对象专业属性读取辅助 ----

String? spaceTypeOf(MapObject space) {
  final prof = space.professional;
  if (prof == null || prof['space'] is! Map) {
    return null;
  }
  return asStringOrNull(asMap(prof['space'])['space_type']);
}

double? spaceAreaOf(MapObject space) {
  final prof = space.professional;
  if (prof == null || prof['space'] is! Map) {
    return null;
  }
  return asDoubleOrNull(asMap(prof['space'])['area_m2']);
}

String? doorOpeningStatusOf(MapObject door) {
  final prof = door.professional;
  if (prof == null || prof['door'] is! Map) {
    return null;
  }
  return asStringOrNull(asMap(prof['door'])['opening_status']);
}

bool doorIsEntranceOf(MapObject door) {
  final prof = door.professional;
  if (prof == null || prof['door'] is! Map) {
    return false;
  }
  return asBool(asMap(prof['door'])['is_entrance']);
}

String? doorSpaceAIdOf(MapObject door) {
  final prof = door.professional;
  if (prof == null || prof['door'] is! Map) {
    return null;
  }
  return asStringOrNull(asMap(prof['door'])['space_a_id']);
}

String? doorSpaceBIdOf(MapObject door) {
  final prof = door.professional;
  if (prof == null || prof['door'] is! Map) {
    return null;
  }
  return asStringOrNull(asMap(prof['door'])['space_b_id']);
}

String spaceTypeLabel(String? value) {
  switch (value) {
    case 'room':
      return '房间';
    case 'corridor':
      return '走廊';
    case 'shop':
      return '商铺';
    case 'public_area':
      return '公共区域';
    case 'office':
      return '办公';
    case 'storage':
      return '仓储';
    default:
      return value == null || value.isEmpty ? '空间' : value;
  }
}

String openingStatusLabel(String? value) {
  switch (value) {
    case 'open':
      return '开启';
    case 'restricted':
      return '受限';
    case 'closed':
      return '关闭';
    case 'unknown':
    default:
      return '未知';
  }
}

String connectionTypeLabel(String? value) {
  switch (value) {
    case 'passage':
      return '通道';
    case 'walkable':
    default:
      return '可通行';
  }
}
