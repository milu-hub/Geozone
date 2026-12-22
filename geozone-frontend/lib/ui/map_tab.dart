import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/formatters.dart';
import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/search.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/state/map_edit_controller.dart';
import 'package:geozone_frontend/ui/indoor_workbench_page.dart';
import 'package:geozone_frontend/ui/widgets/dialogs.dart';
import 'package:geozone_frontend/ui/widgets/map_canvas.dart';
import 'package:geozone_frontend/ui/widgets/status_widgets.dart';

/// 地图页：浏览/选中/搜索/新建对象/收藏/设为导航端点。
class MapTab extends StatefulWidget {
  const MapTab({super.key, required this.onOpenTab});

  final ValueChanged<int> onOpenTab;

  @override
  State<MapTab> createState() => _MapTabState();
}

class _MapTabState extends State<MapTab> {
  final TextEditingController _searchController = TextEditingController();
  final MapEditController _edit = MapEditController();

  @override
  void dispose() {
    _searchController.dispose();
    _edit.dispose();
    super.dispose();
  }

  Future<void> _runSearch(AppState state) async {
    try {
      await state.search(_searchController.text);
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  void _clearSearch(AppState state) {
    _searchController.clear();
    state.clearSearch();
  }

  LatLng _dialogAnchor(AppState state) {
    for (final region in state.regions) {
      final anchor = geometryAnchor(region.geometry);
      if (anchor != null) {
        return anchor;
      }
    }
    for (final object in state.objects) {
      final anchor = geometryAnchor(object.geometry);
      if (anchor != null) {
        return anchor;
      }
    }
    return const LatLng(30.0, 120.0);
  }

  Future<void> _openSearchItem(AppState state, SearchItem item) async {
    try {
      await state.openObject(item.id);
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _toggleFavorite(AppState state, MapObject object) async {
    try {
      await state.toggleObjectFavorite(object);
      if (mounted) {
        showSnack(
          context,
          state.isFavorite('object', object.id) ? '已收藏' : '已取消收藏',
        );
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: _edit,
      builder: (context, _) => _buildContent(context),
    );
  }

  Widget _buildContent(BuildContext context) {
    final state = AppScope.of(context);
    final project = state.selectedProject;
    if (project == null) {
      return EmptyState(
        icon: Icons.map_outlined,
        title: '还没有选择项目',
        subtitle: '选择一个项目，或新建地图项目后开始浏览与编辑',
        action: FilledButton.icon(
          onPressed: () => showCreateProjectDialog(context),
          icon: const Icon(Icons.add),
          label: const Text('新建项目'),
        ),
      );
    }
    return Padding(
      padding: const EdgeInsets.all(12),
      child: Column(
        children: [
          _buildToolbar(context, state),
          const SizedBox(height: 8),
          _buildEditToolbar(context, state),
          if (state.projectError != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Row(
                children: [
                  Icon(
                    Icons.error_outline,
                    size: 16,
                    color: Theme.of(context).colorScheme.error,
                  ),
                  const SizedBox(width: 6),
                  Expanded(
                    child: Text(
                      state.projectError!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.error,
                        fontSize: 12,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          const SizedBox(height: 8),
          Expanded(
            child: LayoutBuilder(
              builder: (context, constraints) {
                final wide = constraints.maxWidth >= 760;
                final mapCard = _buildMapCard(context, state);
                final sidePanel = _buildSidePanel(context, state);
                if (wide) {
                  return Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Expanded(child: mapCard),
                      const SizedBox(width: 12),
                      SizedBox(
                        width: 340,
                        child: Card(
                          clipBehavior: Clip.antiAlias,
                          child: sidePanel,
                        ),
                      ),
                    ],
                  );
                }
                return Column(
                  children: [
                    Expanded(child: mapCard),
                    const SizedBox(height: 8),
                    SizedBox(
                      height: 250,
                      child: Card(
                        clipBehavior: Clip.antiAlias,
                        child: sidePanel,
                      ),
                    ),
                  ],
                );
              },
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildToolbar(BuildContext context, AppState state) {
    final searchField = TextField(
      key: const Key('map_search_field'),
      controller: _searchController,
      textInputAction: TextInputAction.search,
      onSubmitted: (_) => _runSearch(state),
      decoration: InputDecoration(
        hintText: '搜索对象名称或标签',
        prefixIcon: const Icon(Icons.search, size: 20),
        suffixIcon: state.searchQuery == null
            ? null
            : IconButton(
                tooltip: '清除搜索',
                icon: const Icon(Icons.close, size: 18),
                onPressed: () => _clearSearch(state),
              ),
      ),
    );
    final searchButton = FilledButton.tonalIcon(
      key: const Key('map_search_button'),
      onPressed: state.searching
          ? null
          : () => _runSearch(state),
      icon: const Icon(Icons.search, size: 18),
      label: const Text('搜索'),
    );
    final createButton = FilledButton.icon(
      key: const Key('map_create_object'),
      onPressed: () =>
          showCreateObjectDialog(context, anchor: _dialogAnchor(state)),
      icon: const Icon(Icons.add_location_alt_outlined, size: 18),
      label: const Text('新建对象'),
    );
    final indoorButton = OutlinedButton.icon(
      key: const Key('open_indoor_button'),
      onPressed: () {
        Navigator.of(context).push(
          MaterialPageRoute<void>(
            builder: (_) => const IndoorWorkbenchPage(),
          ),
        );
      },
      icon: const Icon(Icons.apartment, size: 18),
      label: const Text('室内地图'),
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < 560) {
          return Column(
            children: [
              searchField,
              const SizedBox(height: 8),
              Align(
                alignment: Alignment.centerRight,
                child: Wrap(
                  alignment: WrapAlignment.end,
                  spacing: 8,
                  runSpacing: 8,
                  children: [searchButton, indoorButton, createButton],
                ),
              ),
            ],
          );
        }
        return Row(
          children: [
            Expanded(child: searchField),
            const SizedBox(width: 8),
            searchButton,
            const SizedBox(width: 8),
            indoorButton,
            const SizedBox(width: 8),
            createButton,
          ],
        );
      },
    );
  }

  Widget _buildEditToolbar(BuildContext context, AppState state) {
    final scheme = Theme.of(context).colorScheme;
    final mode = _edit.mode;
    if (mode == MapEditMode.browse) {
      return Wrap(
        spacing: 8,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          const Text('编辑', style: TextStyle(fontSize: 12)),
          _drawChip(context, 'point', Icons.place_outlined, '绘制点'),
          _drawChip(context, 'line', Icons.polyline_outlined, '绘制线'),
          _drawChip(context, 'polygon', Icons.select_all_outlined, '绘制面'),
          const SizedBox(width: 8),
          _undoRedoButtons(context),
        ],
      );
    }
    if (_edit.isDrawMode) {
      final min = _edit.minDraftPoints;
      final label = mode == MapEditMode.drawPoint
          ? '点击地图放置点'
          : '顶点 ${_edit.draft.length}（≥$min 可完成）';
      return Wrap(
        spacing: 8,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text(
            label,
            style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
          ),
          OutlinedButton(
            key: const Key('map_draw_undo_point'),
            onPressed: _edit.draft.isEmpty
                ? null
                : () => _edit.undoDraftPoint(),
            child: const Text('撤销上一点'),
          ),
          FilledButton(
            key: const Key('map_draw_finish'),
            onPressed: _edit.canFinishDraw ? _finishDraw : null,
            child: Text(mode == MapEditMode.drawPoint ? '保存' : '完成'),
          ),
          TextButton(
            key: const Key('map_draw_cancel'),
            onPressed: () => _edit.setMode(MapEditMode.browse),
            child: const Text('取消'),
          ),
        ],
      );
    }
    if (mode == MapEditMode.edit) {
      return Wrap(
        spacing: 8,
        runSpacing: 6,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          Text(
            '拖动顶点调整几何，松手自动保存',
            style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
          ),
          TextButton(
            key: const Key('map_edit_done'),
            onPressed: () => _edit.stopEditing(),
            child: const Text('完成编辑'),
          ),
          const SizedBox(width: 4),
          _undoRedoButtons(context),
        ],
      );
    }
    return const SizedBox.shrink();
  }

  Widget _drawChip(
    BuildContext context,
    String kind,
    IconData icon,
    String label,
  ) {
    final mode = _edit.mode;
    final selected = (mode == MapEditMode.drawPoint && kind == 'point') ||
        (mode == MapEditMode.drawLine && kind == 'line') ||
        (mode == MapEditMode.drawPolygon && kind == 'polygon');
    return ChoiceChip(
      key: Key('map_draw_$kind'),
      selected: selected,
      avatar: Icon(icon, size: 16),
      label: Text(label),
      onSelected: (_) => _startDraw(kind),
    );
  }

  Widget _undoRedoButtons(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        IconButton(
          key: const Key('map_undo'),
          tooltip: '撤销',
          visualDensity: VisualDensity.compact,
          onPressed: _edit.canUndo ? _undo : null,
          icon: const Icon(Icons.undo, size: 20),
        ),
        IconButton(
          key: const Key('map_redo'),
          tooltip: '恢复',
          visualDensity: VisualDensity.compact,
          onPressed: _edit.canRedo ? _redo : null,
          icon: const Icon(Icons.redo, size: 20),
        ),
      ],
    );
  }

  Future<void> _startDraw(String kind) async {
    final type = await showMapDrawTypeDialog(context, kind);
    if (!mounted || type == null) {
      return;
    }
    AppScope.read(context).selectObject(null);
    _edit.beginDraw(kind, type.id);
  }

  void _onCanvasTap(LatLng point) {
    if (_edit.mode == MapEditMode.drawPoint) {
      _edit.addDraftPoint(point);
      _finishDraw();
      return;
    }
    _edit.addDraftPoint(point);
  }

  Future<void> _finishDraw() async {
    final geometry = _edit.buildGeometry();
    final typeId = _edit.drawObjectTypeId;
    if (geometry == null || typeId == null) {
      return;
    }
    final state = AppScope.read(context);
    final type = state.objectTypeById(typeId);
    final typeLabel = type?.name ?? type?.code ?? '对象';
    final result = await showOutdoorObjectDialog(
      context,
      typeName: typeLabel,
      initialName: '$typeLabel ${state.objects.length + 1}',
    );
    if (!mounted || result == null) {
      return;
    }
    try {
      await state.createObject(
        name: result.name,
        description: result.description,
        objectTypeId: typeId,
        geometry: geometry,
      );
      if (mounted) {
        showSnack(context, '已创建对象「${result.name}」');
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
      return;
    }
    _edit.reset();
  }

  void _onMapSelect(AppState state, MapObject? object) {
    if (_edit.mode == MapEditMode.edit) {
      if (object != null && _edit.startEditing(object)) {
        state.selectObject(object);
      }
      return;
    }
    state.selectObject(object);
  }

  bool _geometryEditable(MapObject object) {
    final type = object.geometry?['type'];
    return type == 'Point' || type == 'LineString' || type == 'Polygon';
  }

  void _editObjectGeometry(MapObject object) {
    if (!_edit.startEditing(object)) {
      showSnack(context, '该对象几何类型暂不支持顶点编辑（仅点/线/单面）', error: true);
      return;
    }
    AppScope.read(context).selectObject(object);
  }

  Future<void> _onVertexDragEnd(int index, LatLng point) async {
    final object = _edit.editingObject;
    if (object == null) {
      return;
    }
    _edit.moveVertex(index, point);
    final oldGeometry = object.geometry;
    final newGeometry = _edit.buildEditedGeometry();
    if (oldGeometry == null || newGeometry == null) {
      return;
    }
    final state = AppScope.read(context);
    try {
      final updated = await state.updateObject(
        object,
        geometry: newGeometry,
      );
      _edit.record(
        VertexEditAction(
          objectId: object.id,
          oldGeometry: oldGeometry,
          newGeometry: newGeometry,
        ),
      );
      if (_edit.editingObject?.id == object.id) {
        _edit.startEditing(updated);
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  void _onBackgroundTap() {
    if (_edit.mode == MapEditMode.edit) {
      _edit.stopEditing();
    }
  }

  MapObject? _objectById(String id) {
    final state = AppScope.read(context);
    for (final object in state.objects) {
      if (object.id == id) {
        return object;
      }
    }
    return null;
  }

  Future<void> _undo() async {
    final action = _edit.popUndo();
    if (action == null) {
      return;
    }
    final object = _objectById(action.objectId);
    if (object == null) {
      if (mounted) {
        showSnack(context, '对象已不存在，无法撤销', error: true);
      }
      return;
    }
    final state = AppScope.read(context);
    try {
      final updated = await state.updateObject(
        object,
        geometry: action.oldGeometry,
      );
      if (_edit.editingObject?.id == object.id) {
        _edit.startEditing(updated);
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _redo() async {
    final action = _edit.popRedo();
    if (action == null) {
      return;
    }
    final object = _objectById(action.objectId);
    if (object == null) {
      if (mounted) {
        showSnack(context, '对象已不存在，无法恢复', error: true);
      }
      return;
    }
    final state = AppScope.read(context);
    try {
      final updated = await state.updateObject(
        object,
        geometry: action.newGeometry,
      );
      if (_edit.editingObject?.id == object.id) {
        _edit.startEditing(updated);
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _deleteObject(MapObject object) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '删除对象',
      message: '确认删除对象「${object.name}」？',
      confirmLabel: '删除',
      destructive: true,
    );
    if (!confirmed || !mounted) {
      return;
    }
    final state = AppScope.read(context);
    try {
      await state.deleteObject(object);
      if (_edit.editingObject?.id == object.id) {
        _edit.stopEditing();
      }
      if (mounted) {
        showSnack(context, '对象已删除');
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  String _mapHint(AppState state) {
    switch (_edit.mode) {
      case MapEditMode.browse:
        return '区域 ${state.regions.length} · 对象 ${state.objects.length} · 拖动平移 / 滚轮缩放 / 点击选中对象';
      case MapEditMode.drawPoint:
        return '点击地图放置点';
      case MapEditMode.drawLine:
      case MapEditMode.drawPolygon:
        return '点击地图依次添加顶点';
      case MapEditMode.edit:
        return '拖动顶点调整几何';
    }
  }

  Widget _buildMapCard(BuildContext context, AppState state) {
    final scheme = Theme.of(context).colorScheme;
    final plan = state.lastPlan;
    final routeLines = <List<LatLng>>[];
    if (plan != null) {
      for (final step in plan.steps) {
        final points = step.outdoorPoints;
        if (points.length >= 2) {
          routeLines.add(points);
        }
      }
    }
    final drawKind = switch (_edit.mode) {
      MapEditMode.drawPoint => 'point',
      MapEditMode.drawLine => 'line',
      MapEditMode.drawPolygon => 'polygon',
      _ => null,
    };
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Stack(
        children: [
          Positioned.fill(
            child: MapCanvas(
              objects: state.objects,
              regions: state.regions,
              routeLines: routeLines,
              selectedObjectId: state.selectedObject?.id,
              onSelectObject: (object) => _onMapSelect(state, object),
              drawKind: drawKind,
              draftPoints: _edit.draft,
              editableKind: _edit.mode == MapEditMode.edit
                  ? _edit.editableKind
                  : null,
              editablePoints: _edit.editablePoints,
              onCanvasTap: _onCanvasTap,
              onVertexDragEnd: _onVertexDragEnd,
              onBackgroundTap: _onBackgroundTap,
            ),
          ),
          if (state.loadingProject)
            const Positioned(
              top: 0,
              left: 0,
              right: 0,
              child: LinearProgressIndicator(minHeight: 3),
            ),
          if (plan != null)
            Positioned(
              top: 10,
              left: 10,
              right: 10,
              child: Align(
                alignment: Alignment.topLeft,
                child: Material(
                  color: scheme.primaryContainer,
                  elevation: 1,
                  borderRadius: BorderRadius.circular(20),
                  child: Padding(
                    padding: const EdgeInsets.only(left: 12, right: 4, top: 4, bottom: 4),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.route, size: 16),
                        const SizedBox(width: 6),
                        Text(
                          '路线 ${formatDistance(plan.distanceM)}',
                          style: const TextStyle(fontSize: 12),
                        ),
                        IconButton(
                          tooltip: '清除路线',
                          visualDensity: VisualDensity.compact,
                          iconSize: 16,
                          onPressed: state.clearPlan,
                          icon: const Icon(Icons.close),
                        ),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          Positioned(
            left: 10,
            bottom: 10,
            child: IgnorePointer(
              child: Material(
                color: scheme.surface.withValues(alpha: 0.88),
                borderRadius: BorderRadius.circular(8),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                  child: Text(
                    _mapHint(state),
                    style: TextStyle(fontSize: 11, color: scheme.onSurfaceVariant),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildSidePanel(BuildContext context, AppState state) {
    final selected = state.selectedObject;
    return Column(
      children: [
        if (state.searchQuery != null) ...[
          _buildSearchSection(context, state),
          const Divider(height: 1),
        ],
        Expanded(
          child: selected != null
              ? _buildObjectDetail(context, state, selected)
              : _buildObjectList(context, state),
        ),
      ],
    );
  }

  Widget _buildSearchSection(BuildContext context, AppState state) {
    final scheme = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 8, 4, 0),
          child: Row(
            children: [
              Text(
                '搜索结果',
                style: Theme.of(context).textTheme.titleSmall,
              ),
              const SizedBox(width: 8),
              FilterChip(
                label: const Text('含公开', style: TextStyle(fontSize: 11)),
                visualDensity: VisualDensity.compact,
                selected: state.includePublicInSearch,
                onSelected: (value) async {
                  try {
                    await state.setIncludePublicInSearch(value);
                  } catch (error) {
                    if (context.mounted) {
                      showSnack(context, friendlyError(error), error: true);
                    }
                  }
                },
              ),
              const Spacer(),
              IconButton(
                tooltip: '清除搜索',
                visualDensity: VisualDensity.compact,
                icon: const Icon(Icons.close, size: 18),
                onPressed: () => _clearSearch(state),
              ),
            ],
          ),
        ),
        if (state.searching) const LinearProgressIndicator(minHeight: 2),
        if (!state.searching && state.searchCompleted && state.searchResults.isEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 6, 12, 10),
            child: Text(
              '未找到匹配“${state.searchQuery}”的对象',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
          )
        else if (state.searchResults.isNotEmpty)
          ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 170),
            child: ListView.builder(
              shrinkWrap: true,
              padding: EdgeInsets.zero,
              itemCount: state.searchResults.length,
              itemBuilder: (context, index) {
                final item = state.searchResults[index];
                final contextSummary = item.context.summary;
                return ListTile(
                  dense: true,
                  visualDensity: VisualDensity.compact,
                  leading: Icon(_geometryIconFromType(item.objectType), size: 20),
                  title: Text(item.name, overflow: TextOverflow.ellipsis),
                  subtitle: Text(
                    contextSummary.isEmpty
                        ? item.objectType
                        : '${item.objectType} · $contextSummary',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(fontSize: 11),
                  ),
                  trailing: Text(
                    item.score.toStringAsFixed(2),
                    style: TextStyle(fontSize: 11, color: scheme.outline),
                  ),
                  onTap: () => _openSearchItem(state, item),
                );
              },
            ),
          )
        else
          const SizedBox(height: 8),
      ],
    );
  }

  Widget _buildObjectList(BuildContext context, AppState state) {
    final scheme = Theme.of(context).colorScheme;
    if (state.objects.isEmpty) {
      return const EmptyState(
        icon: Icons.place_outlined,
        title: '还没有地图对象',
        subtitle: '点击「新建对象」在地图上创建第一个对象',
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 12, 4),
          child: Row(
            children: [
              Text('对象列表', style: Theme.of(context).textTheme.titleSmall),
              const SizedBox(width: 8),
              Text(
                '${state.objects.length}',
                style: TextStyle(fontSize: 12, color: scheme.outline),
              ),
            ],
          ),
        ),
        Expanded(
          child: ListView.separated(
            padding: EdgeInsets.zero,
            itemCount: state.objects.length,
            separatorBuilder: (_, _) => const Divider(height: 1),
            itemBuilder: (context, index) {
              final object = state.objects[index];
              final anchor = geometryAnchor(object.geometry);
              return ListTile(
                dense: true,
                leading: Icon(
                  _geometryIcon(object.geometry),
                  size: 20,
                  color: scheme.primary,
                ),
                title: Text(
                  object.name,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 14),
                ),
                subtitle: Text(
                  '${state.objectTypeName(object)}${object.isIndoor ? ' · 室内' : ''}'
                  '${anchor != null ? ' · ${formatLatLng(anchor.lat, anchor.lng)}' : ''}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 11),
                ),
                trailing: state.isFavorite('object', object.id)
                    ? const Icon(Icons.star, size: 16, color: Color(0xFFF9A825))
                    : null,
                onTap: () => state.selectObject(object),
              );
            },
          ),
        ),
      ],
    );
  }

  Widget _buildObjectDetail(BuildContext context, AppState state, MapObject object) {
    final scheme = Theme.of(context).colorScheme;
    final type = state.objectTypeById(object.objectTypeId);
    final anchor = geometryAnchor(object.geometry);
    final favorite = state.isFavorite('object', object.id);
    final fromOtherProject = !state.isSelectedProjectObject(object);
    final layer = state.layerById(object.layerId);
    return ListView(
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 12),
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Expanded(
              child: Text(
                object.name,
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
            IconButton(
              tooltip: '关闭详情',
              visualDensity: VisualDensity.compact,
              icon: const Icon(Icons.close, size: 18),
              onPressed: () => state.selectObject(null),
            ),
          ],
        ),
        const SizedBox(height: 4),
        Wrap(
          spacing: 6,
          runSpacing: 6,
          children: [
            _tagChip(
              context,
              type?.name ?? type?.code ?? '对象',
              background: scheme.primaryContainer,
            ),
            _tagChip(context, visibilityLabel(object.visibility)),
            _tagChip(context, objectStatusLabel(object.status)),
            if (object.isIndoor) _tagChip(context, '室内'),
            if (fromOtherProject) _tagChip(context, '其他项目', background: scheme.tertiaryContainer),
          ],
        ),
        if (fromOtherProject)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(
              '该对象来自其他项目（公开/共享数据），仅支持查看与收藏。',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
          ),
        if (object.description.isNotEmpty) ...[
          const SizedBox(height: 10),
          Text(object.description, style: const TextStyle(fontSize: 13)),
        ],
        const SizedBox(height: 10),
        _detailRow(context, '版本', 'v${object.version}'),
        _detailRow(context, '图层', layer?.name ?? '无图层'),
        _detailRow(
          context,
          '位置',
          anchor != null ? formatLatLng(anchor.lat, anchor.lng) : '无室外几何',
        ),
        if (object.tags.isNotEmpty)
          _detailRow(context, '标签', object.tags.join('、')),
        if (object.customAttributes.isNotEmpty) ...[
          const SizedBox(height: 8),
          Text('自定义字段', style: Theme.of(context).textTheme.titleSmall),
          const SizedBox(height: 4),
          for (final entry in object.customAttributes.entries)
            Padding(
              padding: const EdgeInsets.only(bottom: 2),
              child: Text(
                '${_attributeLabel(state, object, entry.key)}：${entry.value}',
                style: const TextStyle(fontSize: 12),
              ),
            ),
        ],
        if (object.professional != null && object.professional!.isNotEmpty) ...[
          const SizedBox(height: 8),
          Text('专业属性', style: Theme.of(context).textTheme.titleSmall),
          const SizedBox(height: 4),
          for (final entry in object.professional!.entries)
            Padding(
              padding: const EdgeInsets.only(bottom: 2),
              child: Text(
                _professionalSummary(entry.key, entry.value),
                style: const TextStyle(fontSize: 12),
              ),
            ),
        ],
        const SizedBox(height: 12),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            if (!object.isIndoor && !fromOtherProject) ...[
              OutlinedButton.icon(
                key: const Key('object_edit_geometry'),
                onPressed: _geometryEditable(object)
                    ? () => _editObjectGeometry(object)
                    : null,
                icon: const Icon(Icons.edit_outlined, size: 18),
                label: const Text('编辑几何'),
              ),
              OutlinedButton.icon(
                key: const Key('object_delete'),
                onPressed: () => _deleteObject(object),
                icon: const Icon(Icons.delete_outline, size: 18),
                label: const Text('删除'),
              ),
            ],
            FilledButton.icon(
              key: const Key('favorite_toggle'),
              onPressed: () => _toggleFavorite(state, object),
              icon: Icon(favorite ? Icons.star : Icons.star_border, size: 18),
              label: Text(favorite ? '取消收藏' : '收藏'),
            ),
            OutlinedButton.icon(
              onPressed: () {
                state.setNavigationEndpoint(asOrigin: true, objectId: object.id);
                widget.onOpenTab(2);
              },
              icon: const Icon(Icons.trip_origin, size: 18),
              label: const Text('设为起点'),
            ),
            OutlinedButton.icon(
              onPressed: () {
                state.setNavigationEndpoint(
                  asOrigin: false,
                  objectId: object.id,
                );
                widget.onOpenTab(2);
              },
              icon: const Icon(Icons.location_on_outlined, size: 18),
              label: const Text('设为终点'),
            ),
            if (type?.code == 'building')
              OutlinedButton.icon(
                key: const Key('enter_indoor_button'),
                onPressed: () {
                  Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) =>
                          IndoorWorkbenchPage(initialBuildingId: object.id),
                    ),
                  );
                },
                icon: const Icon(Icons.meeting_room_outlined, size: 18),
                label: const Text('进入室内编辑'),
              ),
          ],
        ),
      ],
    );
  }

  Widget _tagChip(BuildContext context, String label, {Color? background}) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
      decoration: BoxDecoration(
        color: background ?? Theme.of(context).colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Text(label, style: const TextStyle(fontSize: 11)),
    );
  }

  Widget _detailRow(BuildContext context, String label, String value) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 44,
            child: Text(
              label,
              style: TextStyle(
                fontSize: 12,
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
          ),
          Expanded(child: Text(value, style: const TextStyle(fontSize: 12))),
        ],
      ),
    );
  }

  String _attributeLabel(AppState state, MapObject object, String key) {
    final type = state.objectTypeById(object.objectTypeId);
    if (type != null) {
      for (final attribute in type.attributes) {
        if (attribute.key == key) {
          return attribute.label;
        }
      }
    }
    return key;
  }

  String _professionalSummary(String key, Object? value) {
    if (value is Map) {
      final parts = value.entries
          .map((entry) => '${entry.key}=${entry.value}')
          .join(' · ');
      return '$key：$parts';
    }
    return '$key：$value';
  }

  IconData _geometryIcon(Map<String, dynamic>? geometry) {
    switch (geometry?['type']) {
      case 'Point':
      case 'MultiPoint':
        return Icons.place;
      case 'LineString':
      case 'MultiLineString':
        return Icons.timeline;
      case 'Polygon':
      case 'MultiPolygon':
        return Icons.crop_square;
      default:
        return Icons.category_outlined;
    }
  }

  IconData _geometryIconFromType(String typeCode) {
    switch (typeCode) {
      case 'building':
        return Icons.apartment;
      case 'road':
        return Icons.timeline;
      case 'poi':
        return Icons.place;
      default:
        return Icons.category_outlined;
    }
  }
}
