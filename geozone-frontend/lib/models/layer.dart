import 'package:geozone_frontend/models/json_utils.dart';

/// 图层（GET /projects/{id}/layers）。
class MapLayer {
  const MapLayer({
    required this.id,
    required this.projectId,
    required this.name,
    required this.orderIndex,
    required this.defaultVisible,
    required this.style,
    required this.version,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String projectId;
  final String name;
  final int orderIndex;
  final bool defaultVisible;
  final Map<String, dynamic> style;
  final int version;
  final DateTime createdAt;
  final DateTime updatedAt;

  factory MapLayer.fromJson(Map<String, dynamic> json) {
    return MapLayer(
      id: asString(json['id']),
      projectId: asString(json['project_id']),
      name: asString(json['name']),
      orderIndex: asInt(json['order_index']),
      defaultVisible: asBool(json['default_visible'], fallback: true),
      style: asMap(json['style']),
      version: asInt(json['version'], fallback: 1),
      createdAt: requireDateTime(json['created_at']),
      updatedAt: requireDateTime(json['updated_at']),
    );
  }
}
