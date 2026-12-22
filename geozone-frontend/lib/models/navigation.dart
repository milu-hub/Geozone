import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/models/json_utils.dart';

/// 导航步骤（outdoor / indoor / connector）。
class NavigationStep {
  const NavigationStep({
    required this.kind,
    this.geometry,
    this.localGeometry,
    this.floorId,
    this.connectorType,
    this.fromLevel,
    this.toLevel,
  });

  final String kind;
  final Map<String, dynamic>? geometry;
  final Map<String, dynamic>? localGeometry;
  final String? floorId;
  final String? connectorType;
  final int? fromLevel;
  final int? toLevel;

  factory NavigationStep.fromJson(Map<String, dynamic> json) {
    return NavigationStep(
      kind: asString(json['kind'], fallback: 'outdoor'),
      geometry: asMapOrNull(json['geometry']),
      localGeometry: asMapOrNull(json['local_geometry']),
      floorId: asStringOrNull(json['floor_id']),
      connectorType: asStringOrNull(json['connector_type']),
      fromLevel: json['from_level'] == null ? null : asInt(json['from_level']),
      toLevel: json['to_level'] == null ? null : asInt(json['to_level']),
    );
  }

  /// 室外步骤几何的 WGS84 点列（用于地图绘制）。
  List<LatLng> get outdoorPoints {
    if (kind != 'outdoor' || geometry == null) {
      return const <LatLng>[];
    }
    return geometryLatLngs(geometry).toList();
  }
}

/// 路线规划结果（POST /navigation/plan）。
class NavigationPlan {
  const NavigationPlan({
    required this.distanceM,
    required this.steps,
    required this.warnings,
  });

  final double distanceM;
  final List<NavigationStep> steps;
  final List<String> warnings;

  factory NavigationPlan.fromJson(Map<String, dynamic> json) {
    final rawSteps = json['steps'];
    return NavigationPlan(
      distanceM: asDouble(json['distance_m']),
      steps: rawSteps is List
          ? rawSteps
                .map((item) => NavigationStep.fromJson(asMap(item)))
                .toList()
          : const <NavigationStep>[],
      warnings: asStringList(json['warnings']),
    );
  }
}

/// 导航历史条目（GET /navigation/history）。
class NavigationHistoryItem {
  const NavigationHistoryItem({
    required this.id,
    required this.request,
    this.resultSummary,
    required this.createdAt,
  });

  final String id;
  final Map<String, dynamic> request;
  final Map<String, dynamic>? resultSummary;
  final DateTime createdAt;

  double? get distanceM {
    final value = resultSummary?['distance_m'];
    if (value is num) {
      return value.toDouble();
    }
    return null;
  }

  String get travelMode => asString(request['travel_mode'], fallback: 'foot');

  bool get accessibleOnly => asBool(request['accessible_only']);

  factory NavigationHistoryItem.fromJson(Map<String, dynamic> json) {
    return NavigationHistoryItem(
      id: asString(json['id']),
      request: asMap(json['request']),
      resultSummary: asMapOrNull(json['result_summary']),
      createdAt: requireDateTime(json['created_at']),
    );
  }
}

String travelModeLabel(String mode) => mode == 'vehicle' ? '车辆' : '步行';

String connectorTypeLabel(String? type) {
  switch (type) {
    case 'elevator':
      return '电梯';
    case 'escalator':
      return '扶梯';
    case 'ramp':
      return '坡道';
    case 'stairs':
      return '楼梯';
    default:
      return type ?? '连接器';
  }
}
