import 'package:flutter/foundation.dart';

import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/config.dart';
import 'package:geozone_frontend/models/favorite.dart';
import 'package:geozone_frontend/models/json_utils.dart';
import 'package:geozone_frontend/models/layer.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/navigation.dart';
import 'package:geozone_frontend/models/object_type.dart';
import 'package:geozone_frontend/models/project.dart';
import 'package:geozone_frontend/models/region.dart';
import 'package:geozone_frontend/models/search.dart';
import 'package:geozone_frontend/models/user.dart';
import 'package:geozone_frontend/models/workspace.dart';

enum AppStatus { bootstrapping, unauthenticated, authenticated }

/// 全局应用状态：认证、工作空间/项目上下文、地图数据、收藏、导航与图层面板。
class AppState extends ChangeNotifier {
  AppState({required this.api}) {
    api.onSessionExpired = _handleSessionExpired;
  }

  final ApiClient api;

  AppStatus status = AppStatus.bootstrapping;
  UserMe? user;
  String? startupMessage;

  List<Workspace> workspaces = <Workspace>[];
  String? selectedWorkspaceId;
  List<MapProject> projects = <MapProject>[];
  MapProject? selectedProject;

  bool loadingProject = false;
  String? projectError;

  List<MapObject> objects = <MapObject>[];
  List<Region> regions = <Region>[];
  List<MapLayer> layers = <MapLayer>[];
  List<ObjectType> projectTypes = <ObjectType>[];
  List<ObjectType> platformTypes = <ObjectType>[];

  String? searchQuery;
  List<SearchItem> searchResults = <SearchItem>[];
  bool searching = false;
  bool searchCompleted = false;
  bool includePublicInSearch = false;

  MapObject? selectedObject;

  List<FavoriteItem> favorites = <FavoriteItem>[];
  List<NavigationHistoryItem> history = <NavigationHistoryItem>[];
  NavigationPlan? lastPlan;
  bool planning = false;
  String? navOriginId;
  String? navDestinationId;
  String travelMode = 'foot';
  bool accessibleOnly = false;

  // ---- 派生数据 ----

  List<ObjectType> get allObjectTypes => <ObjectType>[
    ...projectTypes,
    ...platformTypes,
  ];

  Workspace? get selectedWorkspace {
    for (final workspace in workspaces) {
      if (workspace.id == selectedWorkspaceId) {
        return workspace;
      }
    }
    return null;
  }

  List<Workspace> get editableWorkspaces =>
      workspaces.where((workspace) => workspace.canEdit).toList();

  ObjectType? objectTypeById(String id) {
    for (final type in allObjectTypes) {
      if (type.id == id) {
        return type;
      }
    }
    return null;
  }

  String objectTypeName(MapObject object) {
    return objectTypeById(object.objectTypeId)?.name ?? '对象';
  }

  /// 按对象类型 id 查 code（building/space/door/connector 等分类依据）。
  String? objectTypeCode(String objectTypeId) {
    for (final type in projectTypes) {
      if (type.id == objectTypeId) {
        return type.code;
      }
    }
    for (final type in platformTypes) {
      if (type.id == objectTypeId) {
        return type.code;
      }
    }
    return null;
  }

  MapLayer? layerById(String? id) {
    if (id == null) {
      return null;
    }
    for (final layer in layers) {
      if (layer.id == id) {
        return layer;
      }
    }
    return null;
  }

  bool isFavorite(String targetType, String targetId) {
    return favorites.any(
      (item) => item.targetType == targetType && item.targetId == targetId,
    );
  }

  bool isSelectedProjectObject(MapObject object) {
    return selectedProject?.id == object.projectId;
  }

  // ---- 认证与启动 ----

  Future<void> bootstrap() async {
    status = AppStatus.bootstrapping;
    notifyListeners();
    try {
      final tokens = await api.currentTokens();
      if (tokens == null) {
        _setUnauthenticated();
        return;
      }
      user = UserMe.fromJson(asMap(await api.get('/api/v1/users/me')));
      await _loadWorkspacesAndProjects();
      status = AppStatus.authenticated;
      startupMessage = null;
      notifyListeners();
    } on ApiException catch (error) {
      await api.clearTokens();
      _setUnauthenticated(message: error.code == 'NETWORK_ERROR' ? error.message : null);
    } catch (_) {
      await api.clearTokens();
      _setUnauthenticated(message: '恢复登录状态失败，请重新登录');
    }
  }

  void _setUnauthenticated({String? message}) {
    status = AppStatus.unauthenticated;
    user = null;
    startupMessage = message;
    _resetAll();
    notifyListeners();
  }

  void _handleSessionExpired() {
    if (status == AppStatus.unauthenticated) {
      return;
    }
    _setUnauthenticated(message: '登录状态已过期，请重新登录');
  }

  void _resetAll() {
    workspaces = <Workspace>[];
    selectedWorkspaceId = null;
    projects = <MapProject>[];
    selectedProject = null;
    loadingProject = false;
    _clearProjectState();
    favorites = <FavoriteItem>[];
    history = <NavigationHistoryItem>[];
  }

  void _clearProjectState() {
    objects = <MapObject>[];
    regions = <Region>[];
    layers = <MapLayer>[];
    projectTypes = <ObjectType>[];
    platformTypes = <ObjectType>[];
    selectedObject = null;
    searchQuery = null;
    searchResults = <SearchItem>[];
    searching = false;
    searchCompleted = false;
    lastPlan = null;
    navOriginId = null;
    navDestinationId = null;
  }

  Future<UserMe> _fetchMe() async {
    return UserMe.fromJson(asMap(await api.get('/api/v1/users/me')));
  }

  Future<void> _afterAuth(TokenBundle bundle) async {
    await api.setTokens(bundle.accessToken, bundle.refreshToken);
    user = await _fetchMe();
    _resetAll();
    await _loadWorkspacesAndProjects();
    status = AppStatus.authenticated;
    startupMessage = null;
    notifyListeners();
  }

  Future<void> login({
    required String usernameOrEmail,
    required String password,
  }) async {
    final data = await api.post(
      '/api/v1/auth/login',
      body: {'username_or_email': usernameOrEmail, 'password': password},
      authenticated: false,
    );
    await _afterAuth(TokenBundle.fromJson(asMap(data)));
  }

  Future<void> register({
    required String username,
    required String email,
    required String password,
    required String nickname,
  }) async {
    final data = await api.post(
      '/api/v1/auth/register',
      body: {
        'username': username,
        'email': email,
        'password': password,
        'nickname': nickname,
      },
      authenticated: false,
    );
    await _afterAuth(TokenBundle.fromJson(asMap(data)));
  }

  Future<void> logout() async {
    final tokens = await api.currentTokens();
    try {
      if (tokens != null) {
        await api.post(
          '/api/v1/auth/logout',
          body: {'refresh_token': tokens.refreshToken},
        );
      }
    } on ApiException {
      // 登出接口失败不阻塞本地会话清理
    } finally {
      await api.clearTokens();
    }
    _setUnauthenticated();
  }

  // ---- 工作空间与项目 ----

  Future<void> _loadWorkspacesAndProjects() async {
    await _loadWorkspacesInternal();
    await _loadProjectsInternal();
  }

  Future<void> _loadWorkspacesInternal() async {
    final data = await api.get(
      '/api/v1/workspaces',
      query: const {'page': '1', 'page_size': '100'},
    );
    final items = asMap(data)['items'];
    workspaces = items is List
        ? items.map((item) => Workspace.fromJson(asMap(item))).toList()
        : <Workspace>[];
    if (workspaces.isEmpty) {
      selectedWorkspaceId = null;
      return;
    }
    final stillExists = workspaces.any(
      (workspace) => workspace.id == selectedWorkspaceId,
    );
    if (!stillExists) {
      Workspace? preferred;
      for (final workspace in workspaces) {
        if (workspace.isPersonal) {
          preferred = workspace;
          break;
        }
      }
      selectedWorkspaceId = (preferred ?? workspaces.first).id;
    }
  }

  Future<List<MapProject>> _fetchProjects() async {
    final query = <String, String>{'page': '1', 'page_size': '100'};
    if (selectedWorkspaceId != null) {
      query['workspace_id'] = selectedWorkspaceId!;
    }
    final data = await api.get('/api/v1/projects', query: query);
    final items = asMap(data)['items'];
    return items is List
        ? items.map((item) => MapProject.fromJson(asMap(item))).toList()
        : <MapProject>[];
  }

  Future<void> _loadProjectsInternal({String? preferredProjectId}) async {
    projects = await _fetchProjects();
    final desiredId = preferredProjectId ?? selectedProject?.id;
    MapProject? next;
    for (final project in projects) {
      if (project.id == desiredId) {
        next = project;
        break;
      }
    }
    if (next == null && projects.isNotEmpty) {
      next = projects.first;
    }
    final changed = next?.id != selectedProject?.id;
    selectedProject = next;
    if (changed) {
      _clearProjectState();
    }
    if (next != null) {
      await _loadProjectDataInternal(next.id);
    }
  }

  Future<void> reloadAll() async {
    try {
      await _loadWorkspacesInternal();
      await _loadProjectsInternal(preferredProjectId: selectedProject?.id);
      projectError = null;
    } catch (error) {
      projectError = friendlyError(error);
      rethrow;
    } finally {
      notifyListeners();
    }
  }

  Future<void> selectWorkspace(String workspaceId) async {
    if (selectedWorkspaceId == workspaceId) {
      return;
    }
    selectedWorkspaceId = workspaceId;
    selectedProject = null;
    _clearProjectState();
    notifyListeners();
    await _loadProjectsInternal();
    notifyListeners();
  }

  Future<void> createTeamWorkspace(String name) async {
    final data = await api.post(
      '/api/v1/workspaces',
      body: {'name': name},
    );
    final created = Workspace.fromJson(asMap(data));
    await _loadWorkspacesInternal();
    selectedWorkspaceId = created.id;
    selectedProject = null;
    _clearProjectState();
    await _loadProjectsInternal();
    notifyListeners();
  }

  Future<void> createProject({
    required String workspaceId,
    required String name,
    String? description,
  }) async {
    final trimmedDescription = description?.trim();
    final body = <String, dynamic>{
      'workspace_id': workspaceId,
      'name': name.trim(),
      if (trimmedDescription != null && trimmedDescription.isNotEmpty)
        'description': trimmedDescription,
    };
    final created = MapProject.fromJson(
      asMap(await api.post('/api/v1/projects', body: body)),
    );
    if (selectedWorkspaceId != workspaceId) {
      selectedWorkspaceId = workspaceId;
    }
    selectedProject = created;
    _clearProjectState();
    await _loadProjectsInternal(preferredProjectId: created.id);
    notifyListeners();
  }

  Future<void> selectProject(MapProject project) async {
    if (selectedProject?.id == project.id) {
      return;
    }
    selectedProject = project;
    _clearProjectState();
    loadingProject = true;
    notifyListeners();
    try {
      await _loadProjectDataInternal(project.id);
    } finally {
      loadingProject = false;
      notifyListeners();
    }
  }

  Future<void> reloadProject() async {
    final project = selectedProject;
    if (project == null) {
      return;
    }
    loadingProject = true;
    notifyListeners();
    try {
      await _loadProjectDataInternal(project.id);
      projectError = null;
    } catch (error) {
      projectError = friendlyError(error);
      rethrow;
    } finally {
      loadingProject = false;
      notifyListeners();
    }
  }

  Future<void> _loadProjectDataInternal(String projectId) async {
    final results = await Future.wait<dynamic>([
      _fetchObjects(projectId),
      api.get('/api/v1/projects/$projectId/regions'),
      api.get('/api/v1/projects/$projectId/layers'),
      api.get('/api/v1/projects/$projectId/object-types'),
      api.get('/api/v1/object-types/platform'),
      _fetchFavoritesInternal(),
      _fetchHistoryInternal(),
    ]);
    if (selectedProject?.id != projectId) {
      return;
    }
    objects = results[0] as List<MapObject>;
    final rawRegions = results[1];
    regions = rawRegions is List
        ? rawRegions.map((item) => Region.fromJson(asMap(item))).toList()
        : <Region>[];
    final rawLayers = results[2];
    layers = rawLayers is List
        ? rawLayers.map((item) => MapLayer.fromJson(asMap(item))).toList()
        : <MapLayer>[];
    final rawTypes = results[3];
    projectTypes = rawTypes is List
        ? rawTypes.map((item) => ObjectType.fromJson(asMap(item))).toList()
        : <ObjectType>[];
    final rawPlatform = results[4];
    platformTypes = rawPlatform is List
        ? rawPlatform
              .map((item) => ObjectType.fromJson(asMap(item)))
              .toList()
        : <ObjectType>[];
    favorites = results[5] as List<FavoriteItem>;
    history = results[6] as List<NavigationHistoryItem>;

    if (selectedObject != null) {
      final stillExists = selectedObject!.projectId == projectId;
      if (stillExists) {
        MapObject? refreshed;
        for (final object in objects) {
          if (object.id == selectedObject!.id) {
            refreshed = object;
            break;
          }
        }
        selectedObject = refreshed;
      } else {
        selectedObject = null;
      }
    }
    if (navOriginId != null &&
        !objects.any((object) => object.id == navOriginId)) {
      navOriginId = null;
    }
    if (navDestinationId != null &&
        !objects.any((object) => object.id == navDestinationId)) {
      navDestinationId = null;
    }
  }

  Future<List<MapObject>> _fetchObjects(String projectId) async {
    const pageSize = 100;
    final result = <MapObject>[];
    for (var page = 1; page <= 20; page++) {
      final data = await api.get(
        '/api/v1/projects/$projectId/objects',
        query: {'page': '$page', 'page_size': '$pageSize'},
      );
      final map = asMap(data);
      final items = map['items'];
      if (items is! List || items.isEmpty) {
        break;
      }
      result.addAll(items.map((item) => MapObject.fromJson(asMap(item))));
      final total = asInt(map['total'], fallback: result.length);
      if (result.length >= total) {
        break;
      }
    }
    return result;
  }

  Future<void> _refreshObjectsOnly(String projectId) async {
    final fetched = await _fetchObjects(projectId);
    if (selectedProject?.id == projectId) {
      objects = fetched;
    }
  }

  Future<void> reloadProjectTypes() async {
    final project = selectedProject;
    if (project == null) {
      return;
    }
    final data = await api.get('/api/v1/projects/${project.id}/object-types');
    projectTypes = data is List
        ? data.map((item) => ObjectType.fromJson(asMap(item))).toList()
        : <ObjectType>[];
    notifyListeners();
  }

  Future<ObjectType> createObjectType({
    required String code,
    required String name,
    required String geometryKind,
  }) async {
    final project = selectedProject;
    if (project == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先选择项目',
      );
    }
    final data = await api.post(
      '/api/v1/projects/${project.id}/object-types',
      body: {
        'code': code.trim(),
        'name': name.trim(),
        'geometry_kind': geometryKind,
        'attributes': <Object>[],
      },
    );
    final created = ObjectType.fromJson(asMap(data));
    await reloadProjectTypes();
    return created;
  }

  // ---- 对象 ----

  void selectObject(MapObject? object) {
    selectedObject = object;
    notifyListeners();
  }

  Future<void> openObject(String objectId) async {
    for (final object in objects) {
      if (object.id == objectId) {
        selectedObject = object;
        notifyListeners();
        return;
      }
    }
    final data = await api.get('/api/v1/objects/$objectId');
    selectedObject = MapObject.fromJson(asMap(data));
    notifyListeners();
  }

  Future<MapObject> createObject({
    required String name,
    required String objectTypeId,
    required Map<String, dynamic> geometry,
    String? layerId,
    String? description,
  }) async {
    final project = selectedProject;
    if (project == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先选择项目',
      );
    }
    final trimmedDescription = description?.trim();
    final body = <String, dynamic>{
      'object_type_id': objectTypeId,
      'name': name.trim(),
      'geometry': geometry,
    };
    if (layerId != null) {
      body['layer_id'] = layerId;
    }
    if (trimmedDescription != null && trimmedDescription.isNotEmpty) {
      body['description'] = trimmedDescription;
    }
    final data = await api.post(
      '/api/v1/projects/${project.id}/objects',
      body: body,
    );
    final created = MapObject.fromJson(asMap(data));
    await _refreshObjectsOnly(project.id);
    MapObject selected = created;
    for (final object in objects) {
      if (object.id == created.id) {
        selected = object;
        break;
      }
    }
    selectedObject = selected;
    notifyListeners();
    return selected;
  }

  Future<MapObject> updateObject(
    MapObject object, {
    String? name,
    String? description,
    Map<String, dynamic>? geometry,
  }) async {
    final body = <String, dynamic>{'expected_version': object.version};
    if (name != null) {
      body['name'] = name.trim();
    }
    if (description != null) {
      body['description'] = description.trim();
    }
    if (geometry != null) {
      body['geometry'] = geometry;
    }
    final data = await api.patch('/api/v1/objects/${object.id}', body: body);
    final updated = MapObject.fromJson(asMap(data));
    final projectId = selectedProject?.id;
    if (projectId != null) {
      await _refreshObjectsOnly(projectId);
    }
    MapObject selected = updated;
    for (final item in objects) {
      if (item.id == updated.id) {
        selected = item;
        break;
      }
    }
    if (selectedObject?.id == object.id) {
      selectedObject = selected;
    }
    notifyListeners();
    return selected;
  }

  Future<void> deleteObject(MapObject object) async {
    await api.delete('/api/v1/objects/${object.id}');
    objects = objects.where((item) => item.id != object.id).toList();
    if (selectedObject?.id == object.id) {
      selectedObject = null;
    }
    notifyListeners();
  }

  // ---- 搜索 ----

  Future<void> search(String rawQuery) async {
    final query = rawQuery.trim();
    searchQuery = query;
    searchResults = <SearchItem>[];
    searchCompleted = false;
    if (query.isEmpty) {
      searching = false;
      notifyListeners();
      return;
    }
    searching = true;
    notifyListeners();
    try {
      final parameters = <String, String>{
        'q': query,
        'page': '1',
        'page_size': '30',
        if (includePublicInSearch) 'scope': 'mine,workspace,public',
      };
      final data = await api.get('/api/v1/search', query: parameters);
      if (searchQuery != query) {
        return;
      }
      final items = asMap(data)['items'];
      searchResults = items is List
          ? items.map((item) => SearchItem.fromJson(asMap(item))).toList()
          : <SearchItem>[];
      searchCompleted = true;
    } finally {
      if (searchQuery == query) {
        searching = false;
        notifyListeners();
      }
    }
  }

  void clearSearch() {
    searchQuery = null;
    searchResults = <SearchItem>[];
    searchCompleted = false;
    searching = false;
    notifyListeners();
  }

  Future<void> setIncludePublicInSearch(bool value) async {
    if (includePublicInSearch == value) {
      return;
    }
    includePublicInSearch = value;
    notifyListeners();
    final query = searchQuery;
    if (query != null && query.isNotEmpty) {
      try {
        await search(query);
      } on ApiException {
        // 保留错误提示由下一次搜索触发
      }
    }
  }

  // ---- 收藏 ----

  Future<List<FavoriteItem>> _fetchFavoritesInternal() async {
    final data = await api.get(
      '/api/v1/favorites',
      query: const {'page': '1', 'page_size': '100'},
    );
    final items = asMap(data)['items'];
    return items is List
        ? items.map((item) => FavoriteItem.fromJson(asMap(item))).toList()
        : <FavoriteItem>[];
  }

  Future<void> reloadFavorites() async {
    favorites = await _fetchFavoritesInternal();
    notifyListeners();
  }

  Future<void> toggleObjectFavorite(MapObject object) async {
    if (isFavorite('object', object.id)) {
      await api.delete('/api/v1/favorites/object/${object.id}');
    } else {
      await api.post(
        '/api/v1/favorites',
        body: {'target_type': 'object', 'target_id': object.id},
      );
    }
    favorites = await _fetchFavoritesInternal();
    notifyListeners();
  }

  Future<void> removeFavorite(FavoriteItem item) async {
    await api.delete(
      '/api/v1/favorites/${item.targetType}/${item.targetId}',
    );
    favorites = await _fetchFavoritesInternal();
    notifyListeners();
  }

  // ---- 导航 ----

  Future<List<NavigationHistoryItem>> _fetchHistoryInternal() async {
    final data = await api.get(
      '/api/v1/navigation/history',
      query: const {'page': '1', 'page_size': '50'},
    );
    final items = asMap(data)['items'];
    return items is List
        ? items
              .map((item) => NavigationHistoryItem.fromJson(asMap(item)))
              .toList()
        : <NavigationHistoryItem>[];
  }

  Future<void> reloadHistory() async {
    history = await _fetchHistoryInternal();
    notifyListeners();
  }

  void setTravelMode(String mode) {
    if (travelMode == mode) {
      return;
    }
    travelMode = mode;
    notifyListeners();
  }

  void setAccessibleOnly(bool value) {
    if (accessibleOnly == value) {
      return;
    }
    accessibleOnly = value;
    notifyListeners();
  }

  void setNavigationEndpoint({required bool asOrigin, required String objectId}) {
    if (asOrigin) {
      navOriginId = objectId;
      if (navDestinationId == objectId) {
        navDestinationId = null;
      }
    } else {
      navDestinationId = objectId;
      if (navOriginId == objectId) {
        navOriginId = null;
      }
    }
    notifyListeners();
  }

  void swapNavigationEndpoints() {
    final origin = navOriginId;
    navOriginId = navDestinationId;
    navDestinationId = origin;
    notifyListeners();
  }

  void clearNavigationEndpoints() {
    navOriginId = null;
    navDestinationId = null;
    notifyListeners();
  }

  Future<NavigationPlan> planRoute() async {
    final originId = navOriginId;
    final destinationId = navDestinationId;
    if (originId == null || destinationId == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请选择起点和终点对象',
      );
    }
    planning = true;
    notifyListeners();
    try {
      final data = await api.post(
        '/api/v1/navigation/plan',
        body: {
          'origin': {'kind': 'object', 'object_id': originId},
          'destination': {'kind': 'object', 'object_id': destinationId},
          'travel_mode': travelMode,
          'accessible_only': accessibleOnly,
        },
      );
      final plan = NavigationPlan.fromJson(asMap(data));
      lastPlan = plan;
      history = await _fetchHistoryInternal();
      return plan;
    } finally {
      planning = false;
      notifyListeners();
    }
  }

  void clearPlan() {
    lastPlan = null;
    notifyListeners();
  }

  Future<void> deleteHistory(String historyId) async {
    await api.delete('/api/v1/navigation/history/$historyId');
    history = await _fetchHistoryInternal();
    notifyListeners();
  }

  // ---- 图层 ----

  Future<void> reloadLayers() async {
    final project = selectedProject;
    if (project == null) {
      return;
    }
    final data = await api.get('/api/v1/projects/${project.id}/layers');
    layers = data is List
        ? data.map((item) => MapLayer.fromJson(asMap(item))).toList()
        : <MapLayer>[];
    notifyListeners();
  }

  Future<void> createLayer({
    required String name,
    bool defaultVisible = true,
  }) async {
    final project = selectedProject;
    if (project == null) {
      throw const ApiException(
        statusCode: 422,
        code: 'VALIDATION_ERROR',
        message: '请先选择项目',
      );
    }
    await api.post(
      '/api/v1/projects/${project.id}/layers',
      body: {'name': name.trim(), 'default_visible': defaultVisible},
    );
    await reloadLayers();
  }

  Future<void> updateLayerVisibility(MapLayer layer, bool visible) async {
    try {
      final data = await api.patch(
        '/api/v1/layers/${layer.id}',
        body: {'default_visible': visible, 'expected_version': layer.version},
      );
      final updated = MapLayer.fromJson(asMap(data));
      layers = layers
          .map((item) => item.id == updated.id ? updated : item)
          .toList();
      notifyListeners();
    } on ApiException catch (error) {
      if (error.code == 'OBJECT_VERSION_CONFLICT') {
        await reloadLayers();
      }
      rethrow;
    }
  }

  Future<void> deleteLayer(MapLayer layer) async {
    await api.delete('/api/v1/layers/${layer.id}');
    await reloadLayers();
  }

  /// 供测试/调试使用的接口地址展示。
  String get apiBaseUrl => api.baseUrl.isEmpty ? AppConfig.apiBaseUrl : api.baseUrl;
}
