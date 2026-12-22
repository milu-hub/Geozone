import 'package:geozone_frontend/models/json_utils.dart';

/// 工作空间（GET /workspaces）。
class Workspace {
  const Workspace({
    required this.id,
    required this.name,
    required this.type,
    required this.role,
    required this.memberCount,
    required this.createdAt,
  });

  final String id;
  final String name;
  final String type;
  final String role;
  final int memberCount;
  final DateTime createdAt;

  bool get isPersonal => type == 'personal';

  bool get canEdit => role == 'owner' || role == 'editor';

  factory Workspace.fromJson(Map<String, dynamic> json) {
    return Workspace(
      id: asString(json['id']),
      name: asString(json['name']),
      type: asString(json['type'], fallback: 'personal'),
      role: asString(json['role'], fallback: 'viewer'),
      memberCount: asInt(json['member_count'], fallback: 1),
      createdAt: requireDateTime(json['created_at']),
    );
  }
}

String roleLabel(String role) {
  switch (role) {
    case 'owner':
      return '所有者';
    case 'editor':
      return '编辑者';
    case 'viewer':
      return '只读';
    default:
      return role;
  }
}
