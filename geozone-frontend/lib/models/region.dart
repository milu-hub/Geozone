import 'package:geozone_frontend/models/json_utils.dart';

/// 区域（geometry 由服务端归一为 GeoJSON MultiPolygon，WGS84）。
class Region {
  const Region({
    required this.id,
    required this.projectId,
    this.parentId,
    required this.name,
    required this.geometry,
    required this.version,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String projectId;
  final String? parentId;
  final String name;
  final Map<String, dynamic> geometry;
  final int version;
  final DateTime createdAt;
  final DateTime updatedAt;

  factory Region.fromJson(Map<String, dynamic> json) {
    return Region(
      id: asString(json['id']),
      projectId: asString(json['project_id']),
      parentId: asStringOrNull(json['parent_id']),
      name: asString(json['name']),
      geometry: asMap(json['geometry']),
      version: asInt(json['version'], fallback: 1),
      createdAt: requireDateTime(json['created_at']),
      updatedAt: requireDateTime(json['updated_at']),
    );
  }
}
