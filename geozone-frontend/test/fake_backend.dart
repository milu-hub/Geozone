import 'dart:convert';

import 'package:http/http.dart' as http;

const String _ts = '2026-12-01T00:00:00Z';

http.Response _json(Object body, {int status = 200}) {
  return http.Response.bytes(
    utf8.encode(jsonEncode(body)),
    status,
    headers: const {'content-type': 'application/json; charset=utf-8'},
  );
}

http.Response _error(int status, String code, String message) {
  return _json({
    'code': code,
    'message': message,
    'request_id': 'test-req',
    'details': null,
  }, status: status);
}

http.Response _errorWithDetails(
  int status,
  String code,
  String message,
  Object details,
) {
  return _json({
    'code': code,
    'message': message,
    'request_id': 'test-req',
    'details': details,
  }, status: status);
}

double _toDoubleLocal(Object? value) => value is num ? value.toDouble() : 0.0;

double _polygonAreaLocal(Map<String, dynamic> geometry) {
  final rings = geometry['coordinates'];
  if (rings is! List || rings.isEmpty) {
    return 0;
  }
  final ring = rings.first;
  if (ring is! List || ring.length < 3) {
    return 0;
  }
  var sum = 0.0;
  for (var i = 0; i < ring.length; i++) {
    final p1 = ring[i] as List;
    final p2 = ring[(i + 1) % ring.length] as List;
    sum += _toDoubleLocal(p1[0]) * _toDoubleLocal(p2[1]) -
        _toDoubleLocal(p2[0]) * _toDoubleLocal(p1[1]);
  }
  return (sum.abs() / 2 * 100).roundToDouble() / 100;
}

/// 内存假后端：按接口文档路径返回固定数据并记录请求，覆盖首版全部接口。
class FakeBackend {
  final List<http.Request> requests = <http.Request>[];

  final List<Map<String, dynamic>> workspaces = [
    {
      'id': 'w1',
      'name': '个人空间',
      'type': 'personal',
      'role': 'owner',
      'member_count': 1,
      'created_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> projects = [
    {
      'id': 'p1',
      'workspace_id': 'w1',
      'name': '演示村庄',
      'description': '冒烟演示项目',
      'status': 'active',
      'role': 'owner',
      'object_count': 2,
      'created_by': 'u1',
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> types = [
    {
      'id': 't1',
      'project_id': 'p1',
      'code': 'farm',
      'name': '农田',
      'icon': null,
      'geometry_kind': 'polygon',
      'is_system': false,
      'attributes': <Object>[],
    },
    {
      'id': 't2',
      'project_id': 'p1',
      'code': 'poi',
      'name': '地点',
      'icon': null,
      'geometry_kind': 'point',
      'is_system': false,
      'attributes': <Object>[],
    },
  ];

  final List<Map<String, dynamic>> regions = [
    {
      'id': 'r1',
      'project_id': 'p1',
      'parent_id': null,
      'name': '东区',
      'geometry': {
        'type': 'MultiPolygon',
        'coordinates': [
          [
            [
              [120.0, 30.0],
              [120.05, 30.0],
              [120.05, 30.05],
              [120.0, 30.05],
              [120.0, 30.0],
            ],
          ],
        ],
      },
      'version': 1,
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> layers = [
    {
      'id': 'l1',
      'project_id': 'p1',
      'name': '默认图层',
      'order_index': 0,
      'default_visible': true,
      'style': <String, Object>{},
      'version': 1,
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> objects = [
    {
      'id': 'o1',
      'project_id': 'p1',
      'object_type_id': 't1',
      'layer_id': null,
      'region_id': 'r1',
      'parent_id': null,
      'name': '演示农田',
      'description': '东区 3 号农田',
      'geometry': {
        'type': 'Polygon',
        'coordinates': [
          [
            [120.001, 30.001],
            [120.011, 30.001],
            [120.011, 30.011],
            [120.001, 30.011],
            [120.001, 30.001],
          ],
        ],
      },
      'local_geometry': null,
      'floor_id': null,
      'tags': ['农田'],
      'style': <String, Object>{},
      'custom_attributes': <String, Object>{},
      'visibility': 'private',
      'status': 'draft',
      'version': 1,
      'owner_id': 'u1',
      'created_at': _ts,
      'updated_at': _ts,
    },
    {
      'id': 'o2',
      'project_id': 'p1',
      'object_type_id': 't2',
      'layer_id': null,
      'region_id': 'r1',
      'parent_id': null,
      'name': '东区泵站',
      'description': '',
      'geometry': {
        'type': 'Point',
        'coordinates': [120.02, 30.005],
      },
      'local_geometry': null,
      'floor_id': null,
      'tags': <String>[],
      'style': <String, Object>{},
      'custom_attributes': <String, Object>{},
      'visibility': 'private',
      'status': 'draft',
      'version': 1,
      'owner_id': 'u1',
      'created_at': _ts,
      'updated_at': _ts,
    },
  ];

  final List<Map<String, dynamic>> favorites = [];
  final List<Map<String, dynamic>> history = [];

  final List<Map<String, dynamic>> platformTypes = [
    {
      'id': 'pt-building',
      'project_id': null,
      'code': 'building',
      'name': '建筑',
      'icon': null,
      'geometry_kind': 'polygon',
      'is_system': true,
      'attributes': <Object>[],
    },
    {
      'id': 'pt-building-entrance',
      'project_id': null,
      'code': 'building_entrance',
      'name': '建筑入口',
      'icon': null,
      'geometry_kind': 'point',
      'is_system': true,
      'attributes': <Object>[],
    },
    {
      'id': 'pt-space',
      'project_id': null,
      'code': 'space',
      'name': '空间',
      'icon': null,
      'geometry_kind': 'polygon',
      'is_system': true,
      'attributes': <Object>[],
    },
    {
      'id': 'pt-door',
      'project_id': null,
      'code': 'door',
      'name': '门',
      'icon': null,
      'geometry_kind': 'point',
      'is_system': true,
      'attributes': <Object>[],
    },
    {
      'id': 'pt-connector',
      'project_id': null,
      'code': 'connector',
      'name': '连接器',
      'icon': null,
      'geometry_kind': 'point',
      'is_system': true,
      'attributes': <Object>[],
    },
  ];
  final Map<String, Map<String, dynamic>> buildingRecords = {};
  final Map<String, Map<String, dynamic>> attachmentRecords = {};
  final Map<String, List<int>> uploadedObjectBytes = {};
  final Map<String, List<Map<String, dynamic>>> floorConnections = {};
  final Map<String, Map<String, dynamic>> tasks = {};
  int _seq = 1000;

  String typeCodeFor(String typeId) => _typeCode(typeId);

  String _typeCode(String? typeId) {
    for (final type in [...types, ...platformTypes]) {
      if (type['id'] == typeId) {
        return type['code'] as String;
      }
    }
    return 'unknown';
  }

  List<Map<String, dynamic>> _floorsOf(String buildingId) {
    final raw = buildingRecords[buildingId]?['floors'];
    if (raw is List) {
      return raw.cast<Map<String, dynamic>>();
    }
    return <Map<String, dynamic>>[];
  }

  Map<String, dynamic>? _findFloor(String floorId) {
    for (final record in buildingRecords.values) {
      for (final floor in (record['floors'] as List).cast<Map<String, dynamic>>()) {
        if (floor['id'] == floorId) {
          return floor;
        }
      }
    }
    return null;
  }

  Map<String, dynamic> _tokenResponse() {
    return {
      'access_token': 'access-1',
      'token_type': 'Bearer',
      'expires_in': 900,
      'refresh_token': 'refresh-1',
      'user': {
        'id': 'u1',
        'username': 'demo',
        'nickname': '演示用户',
        'avatar_url': null,
      },
    };
  }

  Map<String, dynamic> _page(List<Map<String, dynamic>> items, Map<String, String> query) {
    return {
      'items': items,
      'page': int.tryParse(query['page'] ?? '1') ?? 1,
      'page_size': int.tryParse(query['page_size'] ?? '20') ?? 20,
      'total': items.length,
    };
  }

  Map<String, dynamic> _favoriteOut(Map<String, dynamic> favorite) {
    final copy = Map<String, dynamic>.from(favorite);
    if (favorite['target_type'] == 'object') {
      final matches = objects.where((object) => object['id'] == favorite['target_id']);
      copy['summary'] = matches.isEmpty
          ? null
          : {
              'id': matches.first['id'],
              'name': matches.first['name'],
              'project_id': matches.first['project_id'],
              'floor_id': null,
            };
    } else {
      copy['summary'] = null;
    }
    return copy;
  }

  Future<http.Response> handle(http.Request request) async {
    requests.add(request);
    final path = request.url.path;
    final method = request.method;
    final query = request.url.queryParameters;
    Map<String, dynamic> body = <String, dynamic>{};
    final contentType = request.headers['content-type'] ?? '';
    if (request.bodyBytes.isNotEmpty && contentType.contains('application/json')) {
      body = jsonDecode(request.body) as Map<String, dynamic>;
    }

    // 对象存储直传/直读域名（预签名 URL，不携带 Bearer）
    if (request.url.host == 'upload.test') {
      if (method == 'PUT') {
        uploadedObjectBytes[path.substring(1)] = request.bodyBytes;
        return http.Response('', 200);
      }
      return _error(404, 'NOT_FOUND', '上传路径不存在');
    }
    if (request.url.host == 'files.test') {
      final objectId = path.substring(1);
      final bytes = uploadedObjectBytes[objectId];
      if (bytes == null) {
        return _error(404, 'NOT_FOUND', '对象不存在');
      }
      return http.Response.bytes(
        bytes,
        200,
        headers: const {'content-type': 'image/png'},
      );
    }

    if (method == 'POST' && path == '/api/v1/auth/login') {
      if (body['username_or_email'] == 'demo' &&
          body['password'] == 'Password123') {
        return _json(_tokenResponse());
      }
      return _error(401, 'INVALID_CREDENTIALS', '用户名或密码不正确');
    }
    if (request.headers['Authorization'] != 'Bearer access-1') {
      return _error(401, 'TOKEN_EXPIRED', '访问令牌已过期');
    }
    if (method == 'POST' && path == '/api/v1/auth/logout') {
      return http.Response('', 204);
    }
    if (method == 'GET' && path == '/api/v1/users/me') {
      return _json({
        'id': 'u1',
        'username': 'demo',
        'email': 'demo@example.com',
        'nickname': '演示用户',
        'avatar_url': null,
        'created_at': _ts,
      });
    }
    if (method == 'GET' && path == '/api/v1/workspaces') {
      return _json(_page(workspaces, query));
    }
    if (method == 'POST' && path == '/api/v1/workspaces') {
      final workspace = {
        'id': 'w${++_seq}',
        'name': body['name'],
        'type': 'team',
        'role': 'owner',
        'member_count': 1,
        'created_at': _ts,
      };
      workspaces.add(workspace);
      return _json(workspace, status: 201);
    }
    if (method == 'GET' && path == '/api/v1/projects') {
      final workspaceId = query['workspace_id'];
      final filtered = workspaceId == null
          ? projects
          : projects.where((p) => p['workspace_id'] == workspaceId).toList();
      return _json(_page(filtered, query));
    }
    if (method == 'POST' && path == '/api/v1/projects') {
      final project = {
        'id': 'p${++_seq}',
        'workspace_id': body['workspace_id'],
        'name': body['name'],
        'description': body['description'] ?? '',
        'status': 'active',
        'role': 'owner',
        'object_count': 0,
        'created_by': 'u1',
        'created_at': _ts,
        'updated_at': _ts,
      };
      projects.add(project);
      return _json(project, status: 201);
    }
    if (method == 'GET' && path == '/api/v1/object-types/platform') {
      return _json(platformTypes);
    }

    final projectChild = RegExp(
      r'^/api/v1/projects/([^/]+)/(objects|regions|layers|object-types)$',
    ).firstMatch(path);
    if (projectChild != null) {
      final projectId = projectChild.group(1)!;
      final resource = projectChild.group(2)!;
      if (method == 'GET') {
        switch (resource) {
          case 'objects':
            var items = objects
                .where((object) => object['project_id'] == projectId)
                .toList();
            final floorId = query['floor_id'];
            if (floorId != null) {
              items = items
                  .where((object) => object['floor_id'] == floorId)
                  .toList();
            }
            final typeFilter = query['type'];
            if (typeFilter != null) {
              items = items
                  .where(
                    (object) =>
                        object['object_type_id'] == typeFilter ||
                        _typeCode(object['object_type_id'] as String?) ==
                            typeFilter,
                  )
                  .toList();
            }
            return _json({..._page(items, query), 'next_since': null});
          case 'regions':
            return _json(
              regions.where((region) => region['project_id'] == projectId).toList(),
            );
          case 'layers':
            return _json(
              layers.where((layer) => layer['project_id'] == projectId).toList(),
            );
          case 'object-types':
            return _json(
              types.where((type) => type['project_id'] == projectId).toList(),
            );
        }
      }
      if (method == 'POST' && resource == 'objects') {
        final object = {
          'id': 'o${++_seq}',
          'project_id': projectId,
          'object_type_id': body['object_type_id'],
          'layer_id': body['layer_id'],
          'region_id': null,
          'parent_id': null,
          'name': body['name'],
          'description': body['description'] ?? '',
          'geometry': body['floor_id'] != null ? null : body['geometry'],
          'local_geometry':
              body['floor_id'] != null ? body['local_geometry'] : null,
          'floor_id': body['floor_id'],
          'tags': <Object>[],
          'style': <String, Object>{},
          'custom_attributes': body['custom_attributes'] ?? <String, Object>{},
          'visibility': 'private',
          'status': 'draft',
          'version': 1,
          'owner_id': 'u1',
          'created_at': _ts,
          'updated_at': _ts,
        };
        objects.add(object);
        return _json(object, status: 201);
      }
      if (method == 'POST' && resource == 'layers') {
        final layer = {
          'id': 'l${++_seq}',
          'project_id': projectId,
          'name': body['name'],
          'order_index': layers.length,
          'default_visible': body['default_visible'] ?? true,
          'style': <String, Object>{},
          'version': 1,
          'created_at': _ts,
          'updated_at': _ts,
        };
        layers.add(layer);
        return _json(layer, status: 201);
      }
      if (method == 'POST' && resource == 'object-types') {
        final type = {
          'id': 't${++_seq}',
          'project_id': projectId,
          'code': body['code'],
          'name': body['name'],
          'icon': null,
          'geometry_kind': body['geometry_kind'],
          'is_system': false,
          'attributes': body['attributes'] ?? <Object>[],
        };
        types.add(type);
        return _json(type, status: 201);
      }
    }

    final layerMatch = RegExp(r'^/api/v1/layers/([^/]+)$').firstMatch(path);
    if (layerMatch != null) {
      final layerId = layerMatch.group(1)!;
      final index = layers.indexWhere((layer) => layer['id'] == layerId);
      if (index == -1) {
        return _error(404, 'NOT_FOUND', '图层不存在');
      }
      if (method == 'PATCH') {
        final layer = layers[index];
        if (body['expected_version'] != layer['version']) {
          return _error(409, 'OBJECT_VERSION_CONFLICT', '图层已被他人修改');
        }
        if (body.containsKey('default_visible')) {
          layer['default_visible'] = body['default_visible'];
        }
        layer['version'] = (layer['version'] as int) + 1;
        return _json(layer);
      }
      if (method == 'DELETE') {
        layers.removeAt(index);
        return http.Response('', 204);
      }
    }

    // ---- 附件（14.x，底图上传测试用）----
    if (method == 'POST' && path == '/api/v1/attachments/presign') {
      final id = 'att${++_seq}';
      attachmentRecords[id] = <String, dynamic>{
        'id': id,
        'kind': body['kind'],
        'filename': body['filename'],
        'mime': body['mime'],
        'size_bytes': body['size_bytes'],
        'created_at': _ts,
      };
      return _json(<String, dynamic>{
        'attachment_id': id,
        'upload_url': 'http://upload.test/$id',
        'expires_in': 900,
      }, status: 201);
    }
    final attachmentConfirm = RegExp(
      r'^/api/v1/attachments/([^/]+)/confirm$',
    ).firstMatch(path);
    if (attachmentConfirm != null && method == 'POST') {
      final id = attachmentConfirm.group(1)!;
      final record = attachmentRecords[id];
      if (record == null || !uploadedObjectBytes.containsKey(id)) {
        return _error(404, 'UPLOAD_NOT_FOUND', '上传对象不存在');
      }
      return _json(record);
    }
    final attachmentUrl = RegExp(
      r'^/api/v1/attachments/([^/]+)/url$',
    ).firstMatch(path);
    if (attachmentUrl != null && method == 'GET') {
      final id = attachmentUrl.group(1)!;
      if (!attachmentRecords.containsKey(id)) {
        return _error(404, 'NOT_FOUND', '附件不存在');
      }
      return _json(<String, dynamic>{
        'download_url': 'http://files.test/$id',
        'expires_in': 600,
      });
    }

    // ---- 室内模块（M1~M6 测试用）----
    final buildingCreate = RegExp(
      r'^/api/v1/projects/([^/]+)/buildings$',
    ).firstMatch(path);
    if (buildingCreate != null && method == 'POST') {
      final pid = buildingCreate.group(1)!;
      final id = 'b${++_seq}';
      final obj = <String, dynamic>{
        'id': id,
        'project_id': pid,
        'object_type_id': 'pt-building',
        'layer_id': null,
        'region_id': null,
        'parent_id': null,
        'name': body['name'],
        'description': body['description'] ?? '',
        'geometry': body['geometry'],
        'local_geometry': null,
        'floor_id': null,
        'tags': <Object>[],
        'style': <String, Object>{},
        'custom_attributes': <String, Object>{},
        'visibility': body['visibility'] ?? 'private',
        'status': 'draft',
        'version': 1,
        'owner_id': 'u1',
        'professional': {
          'building': {
            'building_type': body['building_type'],
            'address': body['address'],
          },
        },
        'created_at': _ts,
        'updated_at': _ts,
      };
      objects.add(obj);
      buildingRecords[id] = {
        'floors': <Map<String, dynamic>>[],
        'connectors': <Map<String, dynamic>>[],
      };
      return _json({...obj, 'building_id': id, 'floors': <Object>[]}, status: 201);
    }
    final buildingDetail = RegExp(
      r'^/api/v1/buildings/([^/]+)$',
    ).firstMatch(path);
    if (buildingDetail != null && method == 'GET') {
      final bid = buildingDetail.group(1)!;
      final matches = objects.where((o) => o['id'] == bid).toList();
      final record = buildingRecords[bid];
      if (matches.isEmpty || record == null) {
        return _error(404, 'NOT_FOUND', '建筑不存在');
      }
      final floors =
          List<Map<String, dynamic>>.from(record['floors'] as List)
            ..sort(
              (a, b) => (a['level_index'] as int).compareTo(
                b['level_index'] as int,
              ),
            );
      return _json({...matches.first, 'building_id': bid, 'floors': floors});
    }
    final buildingSub = RegExp(
      r'^/api/v1/buildings/([^/]+)/(floors|connectors)$',
    ).firstMatch(path);
    if (buildingSub != null) {
      final bid = buildingSub.group(1)!;
      final resource = buildingSub.group(2)!;
      final record = buildingRecords[bid];
      if (record == null) {
        return _error(404, 'NOT_FOUND', '建筑不存在');
      }
      if (resource == 'connectors') {
        if (method == 'GET') {
          return _json(
            List<Map<String, dynamic>>.from(record['connectors'] as List),
          );
        }
        if (method == 'POST') {
          final type = body['connector_type'] as String;
          final rawPositions = body['positions'] as List? ?? const [];
          final positions =
              rawPositions
                  .map((p) => Map<String, dynamic>.from(p as Map))
                  .toList()
                ..sort(
                  (a, b) => (a['level_index'] as int).compareTo(
                    b['level_index'] as int,
                  ),
                );
          final floors = _floorsOf(bid);
          if (positions.length < 2) {
            return _error(422, 'VALIDATION_ERROR', '连接器至少连接 2 个楼层');
          }
          for (final position in positions) {
            final level = position['level_index'] as int;
            if (!floors.any((f) => f['level_index'] == level)) {
              return _error(422, 'CONNECTOR_FLOOR_MISSING', '连接器楼层不存在');
            }
          }
          const defaultNames = {
            'stairs': '楼梯',
            'elevator': '电梯',
            'escalator': '扶梯',
            'ramp': '坡道',
          };
          final rawName = body['name'];
          final connector = <String, dynamic>{
            'id': 'cx${++_seq}',
            'building_id': bid,
            'name': rawName == null || (rawName as String).isEmpty
                ? defaultNames[type]
                : rawName,
            'connector_type': type,
            'floor_ids': positions.map((p) => p['level_index']).toList(),
            'positions': positions,
            'from_pos': positions.first,
            'to_pos': positions.last,
            'bidirectional': body['bidirectional'] ?? true,
            'is_open': body['is_open'] ?? true,
            'accessible': body['accessible'] ?? false,
            'access_restriction': body['access_restriction'],
            'verified_status': body['verified_status'] ?? 'unverified',
            'version': 1,
          };
          (record['connectors'] as List).add(connector);
          return _json(connector, status: 201);
        }
      }
      if (resource == 'floors' && method == 'POST') {
        final level = body['level_index'] as int;
        final floors = _floorsOf(bid);
        if (floors.any((f) => f['level_index'] == level)) {
          return _error(409, 'LEVEL_INDEX_DUPLICATED', '楼层序号已存在');
        }
        final floor = <String, dynamic>{
          'id': 'f${++_seq}',
          'building_id': bid,
          'name': body['name'],
          'level_index': level,
          'plane_size': body['plane_size'],
          'height_m': body['height_m'],
          'anchor':
              body['anchor'] ??
              {
                'a': 1.0,
                'b': 0.0,
                'c': 0.0,
                'd': 0.0,
                'e': 1.0,
                'f': 0.0,
              },
          'base_attachment_id': null,
          'version': 1,
          'created_at': _ts,
          'updated_at': _ts,
        };
        (record['floors'] as List).add(floor);
        floorConnections[floor['id'] as String] = <Map<String, dynamic>>[];
        return _json(floor, status: 201);
      }
    }
    final floorSub = RegExp(
      r'^/api/v1/floors/([^/]+)/(anchor|spaces|doors|connections)$',
    ).firstMatch(path);
    if (floorSub != null) {
      final fid = floorSub.group(1)!;
      final resource = floorSub.group(2)!;
      final floor = _findFloor(fid);
      if (floor == null) {
        return _error(404, 'NOT_FOUND', '楼层不存在');
      }
      if (resource == 'anchor' && method == 'PUT') {
        Map<String, dynamic> anchor;
        if (body['affine'] is Map) {
          final raw = Map<String, dynamic>.from(body['affine'] as Map);
          anchor = <String, dynamic>{
            for (final key in ['a', 'b', 'c', 'd', 'e', 'f'])
              key: _toDoubleLocal(raw[key]),
          };
        } else if (body['control_points'] is List) {
          final points = (body['control_points'] as List).cast<Map>();
          if (points.length < 2) {
            return _error(422, 'VALIDATION_ERROR', 'control_points 至少需要 2 个控制点');
          }
          final local0 = Map<String, dynamic>.from(points[0]['local'] as Map);
          final local1 = Map<String, dynamic>.from(points[1]['local'] as Map);
          final global0 = Map<String, dynamic>.from(points[0]['global'] as Map);
          final global1 = Map<String, dynamic>.from(points[1]['global'] as Map);
          final dx = _toDoubleLocal(local1['x']) - _toDoubleLocal(local0['x']);
          final dy = _toDoubleLocal(local1['y']) - _toDoubleLocal(local0['y']);
          final a = dx == 0
              ? 1.0
              : (_toDoubleLocal(global1['lng']) -
                        _toDoubleLocal(global0['lng'])) /
                    dx;
          final e = dy == 0
              ? 1.0
              : (_toDoubleLocal(global1['lat']) -
                        _toDoubleLocal(global0['lat'])) /
                    dy;
          anchor = <String, dynamic>{
            'a': a,
            'b': 0.0,
            'c': _toDoubleLocal(global0['lng']) - a * _toDoubleLocal(local0['x']),
            'd': 0.0,
            'e': e,
            'f': _toDoubleLocal(global0['lat']) - e * _toDoubleLocal(local0['y']),
          };
        } else {
          return _error(422, 'VALIDATION_ERROR', '缺少 anchor 参数');
        }
        floor['anchor'] = anchor;
        floor['version'] = (floor['version'] as int) + 1;
        final taskId = 'task-${++_seq}';
        final updated = objects.where((o) => o['floor_id'] == fid).length;
        tasks[taskId] = {
          'task_id': taskId,
          'kind': 'floor_reanchor',
          'status': 'done',
          'progress': 100,
          'result': {'updated': updated},
          'error': null,
        };
        return _json({'task_id': taskId}, status: 202);
      }
      if (resource == 'spaces' && method == 'POST') {
        final geom = Map<String, dynamic>.from(body['local_geometry'] as Map);
        final id = 's${++_seq}';
        final obj = <String, dynamic>{
          'id': id,
          'project_id': 'p1',
          'object_type_id': 'pt-space',
          'layer_id': null,
          'region_id': null,
          'parent_id': null,
          'name': body['name'],
          'description': '',
          'geometry': null,
          'local_geometry': geom,
          'floor_id': fid,
          'tags': <Object>[],
          'style': <String, Object>{},
          'custom_attributes': <String, Object>{},
          'visibility': 'private',
          'status': 'draft',
          'version': 1,
          'owner_id': 'u1',
          'professional': {
            'space': {
              'floor_id': fid,
              'space_type': body['space_type'],
              'area_m2': _polygonAreaLocal(geom),
            },
          },
          'created_at': _ts,
          'updated_at': _ts,
        };
        objects.add(obj);
        return _json(obj, status: 201);
      }
      if (resource == 'doors' && method == 'POST') {
        final id = 'd${++_seq}';
        final obj = <String, dynamic>{
          'id': id,
          'project_id': 'p1',
          'object_type_id': 'pt-door',
          'layer_id': null,
          'region_id': null,
          'parent_id': null,
          'name': body['name'] ?? (body['is_entrance'] == true ? '入口' : '门'),
          'description': '',
          'geometry': null,
          'local_geometry': Map<String, dynamic>.from(
            body['local_geometry'] as Map,
          ),
          'floor_id': fid,
          'tags': <Object>[],
          'style': <String, Object>{},
          'custom_attributes': <String, Object>{},
          'visibility': 'private',
          'status': 'draft',
          'version': 1,
          'owner_id': 'u1',
          'professional': {
            'door': {
              'floor_id': fid,
              'space_a_id': body['space_a_id'],
              'space_b_id': body['space_b_id'],
              'is_entrance': body['is_entrance'] ?? false,
              'opening_status': body['opening_status'] ?? 'unknown',
            },
          },
          'created_at': _ts,
          'updated_at': _ts,
        };
        objects.add(obj);
        return _json(obj, status: 201);
      }
      if (resource == 'connections') {
        if (method == 'GET') {
          return _json(floorConnections[fid] ?? <Map<String, dynamic>>[]);
        }
        if (method == 'POST') {
          final a = body['space_a_id'];
          final b = body['space_b_id'];
          if (a == b) {
            return _error(422, 'VALIDATION_ERROR', '两端为同一空间');
          }
          final list = floorConnections.putIfAbsent(
            fid,
            () => <Map<String, dynamic>>[],
          );
          final duplicate = list.any(
            (c) =>
                (c['space_a_id'] == a && c['space_b_id'] == b) ||
                (c['space_a_id'] == b && c['space_b_id'] == a),
          );
          if (duplicate) {
            return _error(422, 'VALIDATION_ERROR', '该连接已存在');
          }
          final conn = <String, dynamic>{
            'id': 'cn${++_seq}',
            'floor_id': fid,
            'space_a_id': a,
            'space_b_id': b,
            'connection_type': body['connection_type'] ?? 'walkable',
            'is_open': body['is_open'] ?? true,
          };
          list.add(conn);
          return _json(conn, status: 201);
        }
      }
    }
    final floorItem = RegExp(r'^/api/v1/floors/([^/]+)$').firstMatch(path);
    if (floorItem != null) {
      final fid = floorItem.group(1)!;
      final floor = _findFloor(fid);
      if (floor == null) {
        return _error(404, 'NOT_FOUND', '楼层不存在');
      }
      if (method == 'PATCH') {
        if (body['expected_version'] != floor['version']) {
          return _error(409, 'OBJECT_VERSION_CONFLICT', '楼层已被他人修改');
        }
        if (body['name'] != null) {
          floor['name'] = body['name'];
        }
        if (body['level_index'] != null) {
          final level = body['level_index'] as int;
          final floors = _floorsOf(floor['building_id'] as String);
          if (floors.any(
            (f) => f['id'] != fid && f['level_index'] == level,
          )) {
            return _error(409, 'LEVEL_INDEX_DUPLICATED', '楼层序号已存在');
          }
          floor['level_index'] = level;
        }
        if (body['plane_size'] != null) {
          floor['plane_size'] = body['plane_size'];
        }
        if (body['height_m'] != null) {
          floor['height_m'] = body['height_m'];
        }
        if (body.containsKey('base_attachment_id')) {
          floor['base_attachment_id'] = body['base_attachment_id'];
        }
        floor['version'] = (floor['version'] as int) + 1;
        return _json(floor);
      }
      if (method == 'DELETE') {
        final objCount = objects.where((o) => o['floor_id'] == fid).length;
        if (objCount > 0) {
          return _errorWithDetails(
            422,
            'VALIDATION_ERROR',
            '楼层下存在对象，无法删除',
            {'objects': objCount},
          );
        }
        final connections = floorConnections[fid]?.length ?? 0;
        if (connections > 0) {
          return _errorWithDetails(
            422,
            'VALIDATION_ERROR',
            '楼层下存在同层连接，无法删除',
            {'connections': connections},
          );
        }
        final record = buildingRecords[floor['building_id']];
        final connectorRefs = ((record?['connectors'] as List?) ?? const [])
            .where(
              (c) => (c['floor_ids'] as List).contains(floor['level_index']),
            )
            .length;
        if (connectorRefs > 0) {
          return _errorWithDetails(
            422,
            'VALIDATION_ERROR',
            '跨楼层连接器引用了该楼层，无法删除',
            {'connectors': connectorRefs},
          );
        }
        if (record != null) {
          (record['floors'] as List).remove(floor);
        }
        floorConnections.remove(fid);
        return http.Response('', 204);
      }
    }
    final spacePatch = RegExp(r'^/api/v1/spaces/([^/]+)$').firstMatch(path);
    if (spacePatch != null && method == 'PATCH') {
      final sid = spacePatch.group(1)!;
      final matches = objects.where((o) => o['id'] == sid).toList();
      if (matches.isEmpty) {
        return _error(404, 'NOT_FOUND', '空间不存在');
      }
      final obj = matches.first;
      if (body['expected_version'] != obj['version']) {
        return _error(409, 'OBJECT_VERSION_CONFLICT', '空间已被他人修改');
      }
      if (body['name'] != null) {
        obj['name'] = body['name'];
      }
      final prof = obj['professional'] is Map
          ? Map<String, dynamic>.from(obj['professional'] as Map)
          : <String, dynamic>{};
      final spaceProf = prof['space'] is Map
          ? Map<String, dynamic>.from(prof['space'] as Map)
          : <String, dynamic>{};
      if (body['local_geometry'] != null) {
        final geom = Map<String, dynamic>.from(body['local_geometry'] as Map);
        obj['local_geometry'] = geom;
        spaceProf['area_m2'] = _polygonAreaLocal(geom);
      }
      if (body['space_type'] != null) {
        spaceProf['space_type'] = body['space_type'];
      }
      if (spaceProf.isNotEmpty) {
        prof['space'] = spaceProf;
        obj['professional'] = prof;
      }
      obj['version'] = (obj['version'] as int) + 1;
      return _json(obj);
    }
    final connectionItem = RegExp(
      r'^/api/v1/connections/([^/]+)$',
    ).firstMatch(path);
    if (connectionItem != null) {
      final cid = connectionItem.group(1)!;
      Map<String, dynamic>? found;
      String? foundFloorId;
      for (final entry in floorConnections.entries) {
        for (final conn in entry.value) {
          if (conn['id'] == cid) {
            found = conn;
            foundFloorId = entry.key;
          }
        }
      }
      if (found == null) {
        return _error(404, 'NOT_FOUND', '连接不存在');
      }
      if (method == 'PATCH') {
        if (body['is_open'] != null) {
          found['is_open'] = body['is_open'];
        }
        return _json(found);
      }
      if (method == 'DELETE') {
        floorConnections[foundFloorId]?.removeWhere((c) => c['id'] == cid);
        return http.Response('', 204);
      }
    }
    final connectorPatch = RegExp(
      r'^/api/v1/connectors/([^/]+)$',
    ).firstMatch(path);
    if (connectorPatch != null && method == 'PATCH') {
      final cid = connectorPatch.group(1)!;
      Map<String, dynamic>? found;
      for (final record in buildingRecords.values) {
        for (final connector in (record['connectors'] as List)
            .cast<Map<String, dynamic>>()) {
          if (connector['id'] == cid) {
            found = connector;
          }
        }
      }
      if (found == null) {
        return _error(404, 'NOT_FOUND', '连接器不存在');
      }
      if (body['expected_version'] != found['version']) {
        return _error(409, 'OBJECT_VERSION_CONFLICT', '连接器已被他人修改');
      }
      for (final key in [
        'name',
        'connector_type',
        'bidirectional',
        'is_open',
        'accessible',
        'verified_status',
        'access_restriction',
      ]) {
        if (body.containsKey(key)) {
          found[key] = body[key];
        }
      }
      if (body['positions'] != null) {
        final positions =
            (body['positions'] as List)
                .map((p) => Map<String, dynamic>.from(p as Map))
                .toList()
              ..sort(
                (a, b) => (a['level_index'] as int).compareTo(
                  b['level_index'] as int,
                ),
              );
        found['positions'] = positions;
        found['floor_ids'] = positions.map((p) => p['level_index']).toList();
        found['from_pos'] = positions.first;
        found['to_pos'] = positions.last;
      }
      found['version'] = (found['version'] as int) + 1;
      return _json(found);
    }
    final taskMatch = RegExp(r'^/api/v1/tasks/([^/]+)$').firstMatch(path);
    if (taskMatch != null && method == 'GET') {
      final task = tasks[taskMatch.group(1)!];
      if (task == null) {
        return _error(404, 'TASK_NOT_FOUND', '任务不存在');
      }
      return _json(task);
    }

    final objectMatch = RegExp(r'^/api/v1/objects/([^/]+)$').firstMatch(path);
    if (objectMatch != null) {
      final objectId = objectMatch.group(1)!;
      final matches = objects.where((object) => object['id'] == objectId).toList();
      if (method == 'GET') {
        if (matches.isEmpty) {
          return _error(404, 'NOT_FOUND', '对象不存在');
        }
        return _json(matches.first);
      }
      if (method == 'PATCH') {
        if (matches.isEmpty) {
          return _error(404, 'NOT_FOUND', '对象不存在');
        }
        final obj = matches.first;
        if (body['expected_version'] != obj['version']) {
          return _error(409, 'OBJECT_VERSION_CONFLICT', '对象已被他人修改');
        }
        if (body['name'] != null) {
          obj['name'] = body['name'];
        }
        if (body.containsKey('description')) {
          obj['description'] = body['description'] ?? '';
        }
        if (body['local_geometry'] != null) {
          obj['local_geometry'] = body['local_geometry'];
        }
        if (body['geometry'] != null) {
          obj['geometry'] = body['geometry'];
        }
        if (body['professional'] is Map) {
          final incoming = Map<String, dynamic>.from(body['professional'] as Map);
          final prof = obj['professional'] is Map
              ? Map<String, dynamic>.from(obj['professional'] as Map)
              : <String, dynamic>{};
          if (incoming['door'] is Map) {
            final doorProf = prof['door'] is Map
                ? Map<String, dynamic>.from(prof['door'] as Map)
                : <String, dynamic>{};
            doorProf.addAll(Map<String, dynamic>.from(incoming['door'] as Map));
            prof['door'] = doorProf;
          }
          obj['professional'] = prof;
        }
        obj['version'] = (obj['version'] as int) + 1;
        return _json(obj);
      }
      if (method == 'DELETE') {
        objects.removeWhere((o) => o['id'] == objectId);
        for (final record in buildingRecords.values) {
          (record['connectors'] as List).removeWhere((c) => c['id'] == objectId);
        }
        return http.Response('', 204);
      }
    }

    if (method == 'GET' && path == '/api/v1/favorites') {
      return _json(_page(favorites.map(_favoriteOut).toList(), query));
    }
    if (method == 'POST' && path == '/api/v1/favorites') {
      final existing = favorites.where(
        (item) =>
            item['target_type'] == body['target_type'] &&
            item['target_id'] == body['target_id'],
      );
      if (existing.isNotEmpty) {
        return _json(_favoriteOut(existing.first));
      }
      final favorite = {
        'target_type': body['target_type'],
        'target_id': body['target_id'],
        'created_at': _ts,
      };
      favorites.add(favorite);
      return _json(_favoriteOut(favorite), status: 201);
    }
    final favoriteMatch = RegExp(
      r'^/api/v1/favorites/(object|route|region)/([^/]+)$',
    ).firstMatch(path);
    if (favoriteMatch != null && method == 'DELETE') {
      favorites.removeWhere(
        (item) =>
            item['target_type'] == favoriteMatch.group(1) &&
            item['target_id'] == favoriteMatch.group(2),
      );
      return http.Response('', 204);
    }

    if (method == 'GET' && path == '/api/v1/search') {
      final q = query['q'] ?? '';
      final items = <Map<String, dynamic>>[];
      for (final object in objects) {
        if (q.isNotEmpty && !(object['name'] as String).contains(q)) {
          continue;
        }
        final typeMatches = types.where(
          (type) => type['id'] == object['object_type_id'],
        );
        items.add({
          'id': object['id'],
          'name': object['name'],
          'object_type': typeMatches.isEmpty ? 'unknown' : typeMatches.first['code'],
          'context': {
            'project': '演示村庄',
            'region': '东区',
            'building': null,
            'floor': null,
          },
          'geometry': object['geometry'],
          'score': 0.92,
        });
      }
      return _json({
        'items': items,
        'page': 1,
        'page_size': 30,
        'total': items.length,
      });
    }

    if (method == 'POST' && path == '/api/v1/navigation/plan') {
      final plan = {
        'distance_m': 128.5,
        'steps': [
          {
            'kind': 'outdoor',
            'geometry': {
              'type': 'LineString',
              'coordinates': [
                [120.001, 30.001],
                [120.02, 30.005],
              ],
            },
          },
        ],
        'warnings': ['部分道路未经核实'],
      };
      history.add({
        'id': 'h${++_seq}',
        'request': body,
        'result_summary': {'distance_m': 128.5, 'step_count': 1},
        'created_at': _ts,
      });
      return _json(plan);
    }
    if (method == 'GET' && path == '/api/v1/navigation/history') {
      return _json(_page(history, query));
    }
    final historyMatch = RegExp(
      r'^/api/v1/navigation/history/([^/]+)$',
    ).firstMatch(path);
    if (historyMatch != null && method == 'DELETE') {
      history.removeWhere((item) => item['id'] == historyMatch.group(1));
      return http.Response('', 204);
    }

    return _error(404, 'NOT_FOUND', '未匹配的假后端路径: $method $path');
  }
}
