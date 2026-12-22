import 'package:geozone_frontend/models/json_utils.dart';

class AttributeDef {
  const AttributeDef({
    required this.id,
    required this.key,
    required this.label,
    required this.fieldType,
    required this.required,
    required this.searchable,
    required this.schemaVersion,
    this.options,
    this.defaultValue,
  });

  final String id;
  final String key;
  final String label;
  final String fieldType;
  final bool required;
  final bool searchable;
  final int schemaVersion;
  final Object? options;
  final Object? defaultValue;

  factory AttributeDef.fromJson(Map<String, dynamic> json) {
    return AttributeDef(
      id: asString(json['id']),
      key: asString(json['key']),
      label: asString(json['label']),
      fieldType: asString(json['field_type'], fallback: 'text'),
      required: asBool(json['required']),
      searchable: asBool(json['searchable']),
      schemaVersion: asInt(json['schema_version'], fallback: 1),
      options: json['options'],
      defaultValue: json['default_value'],
    );
  }
}

/// 对象类型（项目自定义 + 平台预置）。
class ObjectType {
  const ObjectType({
    required this.id,
    this.projectId,
    required this.code,
    required this.name,
    this.icon,
    required this.geometryKind,
    required this.isSystem,
    required this.attributes,
  });

  final String id;
  final String? projectId;
  final String code;
  final String name;
  final String? icon;
  final String geometryKind;
  final bool isSystem;
  final List<AttributeDef> attributes;

  bool get isPlatform => projectId == null || projectId!.isEmpty;

  factory ObjectType.fromJson(Map<String, dynamic> json) {
    final attributes = json['attributes'];
    return ObjectType(
      id: asString(json['id']),
      projectId: asStringOrNull(json['project_id']),
      code: asString(json['code']),
      name: asString(json['name']),
      icon: asStringOrNull(json['icon']),
      geometryKind: asString(json['geometry_kind'], fallback: 'any'),
      isSystem: asBool(json['is_system']),
      attributes: attributes is List
          ? attributes
                .map((item) => AttributeDef.fromJson(asMap(item)))
                .toList()
          : const <AttributeDef>[],
    );
  }
}
