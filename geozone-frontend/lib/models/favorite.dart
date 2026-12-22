import 'package:geozone_frontend/models/json_utils.dart';

/// 收藏条目（GET /favorites）。
class FavoriteItem {
  const FavoriteItem({
    required this.targetType,
    required this.targetId,
    required this.createdAt,
    this.summary,
  });

  final String targetType;
  final String targetId;
  final DateTime createdAt;
  final Map<String, dynamic>? summary;

  String? get summaryName => summary?['name']?.toString();

  factory FavoriteItem.fromJson(Map<String, dynamic> json) {
    return FavoriteItem(
      targetType: asString(json['target_type']),
      targetId: asString(json['target_id']),
      createdAt: requireDateTime(json['created_at']),
      summary: asMapOrNull(json['summary']),
    );
  }
}

String favoriteTypeLabel(String type) {
  switch (type) {
    case 'object':
      return '对象';
    case 'route':
      return '路线';
    case 'region':
      return '区域';
    default:
      return type;
  }
}
