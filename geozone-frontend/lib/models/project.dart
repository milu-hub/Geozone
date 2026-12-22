import 'package:geozone_frontend/models/json_utils.dart';

/// 地图项目（GET /projects 列表项）。
class MapProject {
  const MapProject({
    required this.id,
    required this.workspaceId,
    required this.name,
    required this.description,
    required this.status,
    required this.role,
    required this.objectCount,
    this.createdBy,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String workspaceId;
  final String name;
  final String description;
  final String status;
  final String role;
  final int objectCount;
  final String? createdBy;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get canEdit => role == 'owner' || role == 'editor';

  factory MapProject.fromJson(Map<String, dynamic> json) {
    return MapProject(
      id: asString(json['id']),
      workspaceId: asString(json['workspace_id']),
      name: asString(json['name']),
      description: asString(json['description']),
      status: asString(json['status'], fallback: 'active'),
      role: asString(json['role'], fallback: 'viewer'),
      objectCount: asInt(json['object_count']),
      createdBy: asStringOrNull(json['created_by']),
      createdAt: requireDateTime(json['created_at']),
      updatedAt: requireDateTime(json['updated_at']),
    );
  }
}
