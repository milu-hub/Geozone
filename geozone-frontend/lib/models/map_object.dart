import 'package:geozone_frontend/models/json_utils.dart';

/// 地图对象（室外 geometry / 室内 local_geometry）。
class MapObject {
  const MapObject({
    required this.id,
    required this.projectId,
    required this.objectTypeId,
    this.layerId,
    this.regionId,
    this.parentId,
    required this.name,
    required this.description,
    this.geometry,
    this.localGeometry,
    this.floorId,
    required this.tags,
    required this.style,
    required this.customAttributes,
    required this.visibility,
    required this.status,
    required this.version,
    required this.ownerId,
    required this.createdAt,
    required this.updatedAt,
    this.professional,
  });

  final String id;
  final String projectId;
  final String objectTypeId;
  final String? layerId;
  final String? regionId;
  final String? parentId;
  final String name;
  final String description;
  final Map<String, dynamic>? geometry;
  final Map<String, dynamic>? localGeometry;
  final String? floorId;
  final List<String> tags;
  final Map<String, dynamic> style;
  final Map<String, dynamic> customAttributes;
  final String visibility;
  final String status;
  final int version;
  final String ownerId;
  final DateTime createdAt;
  final DateTime updatedAt;
  final Map<String, dynamic>? professional;

  bool get isIndoor => floorId != null && floorId!.isNotEmpty;

  factory MapObject.fromJson(Map<String, dynamic> json) {
    return MapObject(
      id: asString(json['id']),
      projectId: asString(json['project_id']),
      objectTypeId: asString(json['object_type_id']),
      layerId: asStringOrNull(json['layer_id']),
      regionId: asStringOrNull(json['region_id']),
      parentId: asStringOrNull(json['parent_id']),
      name: asString(json['name']),
      description: asString(json['description']),
      geometry: asMapOrNull(json['geometry']),
      localGeometry: asMapOrNull(json['local_geometry']),
      floorId: asStringOrNull(json['floor_id']),
      tags: asStringList(json['tags']),
      style: asMap(json['style']),
      customAttributes: asStringKeyMap(json['custom_attributes']),
      visibility: asString(json['visibility'], fallback: 'private'),
      status: asString(json['status'], fallback: 'draft'),
      version: asInt(json['version'], fallback: 1),
      ownerId: asString(json['owner_id']),
      createdAt: requireDateTime(json['created_at']),
      updatedAt: requireDateTime(json['updated_at']),
      professional: asMapOrNull(json['professional']),
    );
  }
}

String visibilityLabel(String value) {
  switch (value) {
    case 'private':
      return '私有';
    case 'shared':
      return '共享';
    case 'public':
      return '公开';
    default:
      return value;
  }
}

String objectStatusLabel(String value) {
  switch (value) {
    case 'draft':
      return '草稿';
    case 'pending_review':
      return '待审核';
    case 'published':
      return '已发布';
    case 'archived':
      return '已归档';
    default:
      return value;
  }
}
