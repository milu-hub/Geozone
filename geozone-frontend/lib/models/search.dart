import 'package:geozone_frontend/models/json_utils.dart';

class SearchContext {
  const SearchContext({this.project, this.region, this.building, this.floor});

  final String? project;
  final String? region;
  final String? building;
  final String? floor;

  factory SearchContext.fromJson(Map<String, dynamic> json) {
    return SearchContext(
      project: asStringOrNull(json['project']),
      region: asStringOrNull(json['region']),
      building: asStringOrNull(json['building']),
      floor: asStringOrNull(json['floor']),
    );
  }

  /// 上下文摘要：项目 · 区域 · 建筑 · 楼层（仅非空部分）。
  String get summary {
    final parts = <String>[
      if (project != null && project!.isNotEmpty) project!,
      if (region != null && region!.isNotEmpty) region!,
      if (building != null && building!.isNotEmpty) building!,
      if (floor != null && floor!.isNotEmpty) floor!,
    ];
    return parts.join(' · ');
  }
}

class SearchItem {
  const SearchItem({
    required this.id,
    required this.name,
    required this.objectType,
    required this.context,
    this.geometry,
    required this.score,
  });

  final String id;
  final String name;
  final String objectType;
  final SearchContext context;
  final Map<String, dynamic>? geometry;
  final double score;

  factory SearchItem.fromJson(Map<String, dynamic> json) {
    return SearchItem(
      id: asString(json['id']),
      name: asString(json['name']),
      objectType: asString(json['object_type']),
      context: SearchContext.fromJson(asMap(json['context'])),
      geometry: asMapOrNull(json['geometry']),
      score: asDouble(json['score'], fallback: 1.0),
    );
  }
}
