import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/local_projection.dart';
import 'package:geozone_frontend/models/indoor.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/navigation.dart' show connectorTypeLabel;
import 'package:geozone_frontend/state/indoor_editor_state.dart';
import 'package:geozone_frontend/ui/widgets/indoor_canvas.dart';
import 'package:geozone_frontend/ui/widgets/indoor_dialogs.dart';
import 'package:geozone_frontend/ui/widgets/status_widgets.dart';

/// 室内地图工作台：建筑列表 → 建筑内楼层条/二维编辑器/属性面板。
class IndoorWorkbenchPage extends StatefulWidget {
  const IndoorWorkbenchPage({super.key, this.initialBuildingId});

  final String? initialBuildingId;

  @override
  State<IndoorWorkbenchPage> createState() => _IndoorWorkbenchPageState();
}

class _IndoorWorkbenchPageState extends State<IndoorWorkbenchPage> {
  IndoorEditorState? _editor;
  bool _initialized = false;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_initialized) {
      return;
    }
    _initialized = true;
    final appState = AppScope.read(context);
    final project = appState.selectedProject;
    if (project == null) {
      return;
    }
    final editor = IndoorEditorState(
      api: appState.api,
      projectId: project.id,
      typeCodeOf: appState.objectTypeCode,
    );
    _editor = editor;
    _initialize(editor, widget.initialBuildingId);
  }

  Future<void> _initialize(
    IndoorEditorState editor,
    String? initialBuildingId,
  ) async {
    try {
      await editor.loadBuildings();
      if (initialBuildingId != null && initialBuildingId.isNotEmpty) {
        await editor.openBuilding(initialBuildingId);
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  @override
  void dispose() {
    _editor?.dispose();
    super.dispose();
  }

  Future<void> _refresh(IndoorEditorState editor) async {
    try {
      if (editor.building == null) {
        await editor.loadBuildings();
      } else {
        await editor.reloadBuilding();
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final editor = _editor;
    if (editor == null) {
      return Scaffold(
        appBar: AppBar(title: const Text('室内地图')),
        body: const EmptyState(
          icon: Icons.apartment_outlined,
          title: '还没有选择项目',
          subtitle: '请在地图页选择或创建一个项目后再进入室内编辑',
        ),
      );
    }
    return ListenableBuilder(
      listenable: editor,
      builder: (context, _) {
        final building = editor.building;
        return Scaffold(
          appBar: AppBar(
            leading: IconButton(
              tooltip: building == null ? '返回地图' : '返回建筑列表',
              icon: const Icon(Icons.arrow_back),
              onPressed: () {
                if (editor.building != null) {
                  editor.closeBuilding();
                } else {
                  Navigator.of(context).maybePop();
                }
              },
            ),
            title: Text(building == null ? '室内地图' : building.name),
            actions: [
              if (building != null)
                TextButton(
                  onPressed: editor.closeBuilding,
                  child: const Text('建筑列表'),
                ),
              IconButton(
                tooltip: '刷新',
                onPressed: editor.loading ? null : () => _refresh(editor),
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
          body: building == null
              ? _BuildingListView(editor: editor)
              : _BuildingEditorView(
                  key: ValueKey('indoor-editor-${building.id}'),
                  editor: editor,
                ),
        );
      },
    );
  }
}

class _BuildingListView extends StatelessWidget {
  const _BuildingListView({required this.editor});

  final IndoorEditorState editor;

  Future<void> _open(
    BuildContext context,
    BuildingInfo building,
  ) async {
    try {
      await editor.openBuilding(building.id);
    } catch (error) {
      if (context.mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final buildings = editor.buildings;
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Text(
                '建筑',
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(width: 8),
              Text(
                '${buildings.length}',
                style: TextStyle(fontSize: 12, color: scheme.outline),
              ),
              const Spacer(),
              FilledButton.icon(
                key: const Key('new_building_button'),
                onPressed: () => showBuildingDialog(context, editor),
                icon: const Icon(Icons.add, size: 18),
                label: const Text('新建建筑'),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            '进入建筑后可管理楼层、校准锚定，并在二维平面中绘制空间、门、同层连接与跨层连接器。',
            style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
          ),
          const SizedBox(height: 10),
          if (editor.errorMessage != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(
                editor.errorMessage!,
                style: TextStyle(fontSize: 12, color: scheme.error),
              ),
            ),
          Expanded(
            child: editor.loading && buildings.isEmpty
                ? const Center(child: CircularProgressIndicator())
                : buildings.isEmpty
                ? EmptyState(
                    icon: Icons.apartment_outlined,
                    title: '还没有建筑',
                    subtitle: '新建一个建筑开始搭建多楼层二维室内地图',
                    action: FilledButton.icon(
                      key: const Key('empty_new_building_button'),
                      onPressed: () => showBuildingDialog(context, editor),
                      icon: const Icon(Icons.add, size: 18),
                      label: const Text('新建建筑'),
                    ),
                  )
                : Card(
                    clipBehavior: Clip.antiAlias,
                    child: ListView.separated(
                      itemCount: buildings.length,
                      separatorBuilder: (_, _) => const Divider(height: 1),
                      itemBuilder: (context, index) {
                        final building = buildings[index];
                        final subtitleParts = <String>[
                          building.buildingType == null ||
                                  building.buildingType!.isEmpty
                              ? '建筑'
                              : building.buildingType!,
                          if (building.address != null &&
                              building.address!.isNotEmpty)
                            building.address!,
                          'v${building.object.version}',
                        ];
                        return ListTile(
                          key: Key('building_tile_${building.id}'),
                          leading: CircleAvatar(
                            radius: 18,
                            backgroundColor: scheme.primaryContainer,
                            child: Icon(
                              Icons.apartment,
                              size: 18,
                              color: scheme.onPrimaryContainer,
                            ),
                          ),
                          title: Text(
                            building.name,
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                          subtitle: Text(
                            subtitleParts.join(' · '),
                            style: const TextStyle(fontSize: 12),
                          ),
                          trailing: const Icon(Icons.chevron_right),
                          onTap: () => _open(context, building),
                        );
                      },
                    ),
                  ),
          ),
        ],
      ),
    );
  }
}

class _BuildingEditorView extends StatefulWidget {
  const _BuildingEditorView({super.key, required this.editor});

  final IndoorEditorState editor;

  @override
  State<_BuildingEditorView> createState() => _BuildingEditorViewState();
}

class _BuildingEditorViewState extends State<_BuildingEditorView> {
  IndoorCanvasTool _tool = IndoorCanvasTool.select;
  List<LocalPoint> _draft = <LocalPoint>[];
  String? _selectedSpaceId;
  String? _selectedDoorId;
  String? _selectedConnectorId;
  String? _connectFirstSpaceId;
  String? _selectedCustomId;
  String? _customKind;
  String? _draftCustomTypeId;
  LocalPoint? _cursor;

  IndoorEditorState get editor => widget.editor;

  MapObject? get _selectedSpace {
    final id = _selectedSpaceId;
    if (id == null) {
      return null;
    }
    for (final space in editor.spaces) {
      if (space.id == id) {
        return space;
      }
    }
    return null;
  }

  MapObject? get _selectedDoor {
    final id = _selectedDoorId;
    if (id == null) {
      return null;
    }
    for (final door in editor.doors) {
      if (door.id == id) {
        return door;
      }
    }
    return null;
  }

  ConnectorInfo? get _selectedConnector {
    final id = _selectedConnectorId;
    if (id == null) {
      return null;
    }
    for (final connector in editor.connectors) {
      if (connector.id == id) {
        return connector;
      }
    }
    return null;
  }

  MapObject? get _selectedCustom {
    final id = _selectedCustomId;
    if (id == null) {
      return null;
    }
    for (final object in editor.customObjects) {
      if (object.id == id) {
        return object;
      }
    }
    return null;
  }

  /// 当前选中对象的可拖拽顶点环：空间（单环面）或自定义对象（单环面/线）。
  List<LocalPoint>? get _editableRing {
    if (_tool != IndoorCanvasTool.select) {
      return null;
    }
    final custom = _selectedCustom;
    if (custom != null) {
      final kind = editor.geometryKindOf(custom.objectTypeId);
      if (kind == 'polygon') {
        final polygons = localPolygonsFromGeometry(custom.localGeometry);
        if (polygons.length == 1 && polygons.first.length == 1) {
          return openRing(polygons.first.first);
        }
        return null;
      }
      if (kind == 'line') {
        final points = localPointsFromGeometry(custom.localGeometry).toList();
        return points.length >= 2 ? points : null;
      }
      return null;
    }
    return _editableRingOf(_selectedSpace);
  }

  String _customGeometryLabel(String kind) {
    switch (kind) {
      case 'point':
        return '点';
      case 'line':
        return '线';
      default:
        return '面';
    }
  }

  IconData _customObjectIcon(String kind) {
    switch (kind) {
      case 'point':
        return Icons.place_outlined;
      case 'line':
        return Icons.polyline_outlined;
      default:
        return Icons.select_all_outlined;
    }
  }

  MapObject? get _connectFirstSpace {
    final id = _connectFirstSpaceId;
    if (id == null) {
      return null;
    }
    for (final space in editor.spaces) {
      if (space.id == id) {
        return space;
      }
    }
    return null;
  }

  /// 选中空间的可拖拽顶点环：仅单多边形单外环支持顶点拖拽编辑。
  List<LocalPoint>? _editableRingOf(MapObject? space) {
    if (space == null || _tool != IndoorCanvasTool.select) {
      return null;
    }
    final polygons = localPolygonsFromGeometry(space.localGeometry);
    if (polygons.length != 1 || polygons.first.length != 1) {
      return null;
    }
    return openRing(polygons.first.first);
  }

  void _setTool(IndoorCanvasTool tool) {
    setState(() {
      _tool = tool;
      _draft = <LocalPoint>[];
      _connectFirstSpaceId = null;
      _customKind = null;
      _draftCustomTypeId = null;
      if (tool != IndoorCanvasTool.select) {
        _selectedSpaceId = null;
        _selectedDoorId = null;
        _selectedConnectorId = null;
        _selectedCustomId = null;
      }
    });
  }

  Future<void> _startCustomDraw(String kind) async {
    final type = await showIndoorCustomTypeDialog(context, editor, kind);
    if (!mounted || type == null) {
      return;
    }
    final tool = switch (kind) {
      'point' => IndoorCanvasTool.drawCustomPoint,
      'line' => IndoorCanvasTool.drawCustomLine,
      _ => IndoorCanvasTool.drawCustomArea,
    };
    setState(() {
      _tool = tool;
      _draft = <LocalPoint>[];
      _customKind = kind;
      _draftCustomTypeId = type.id;
      _connectFirstSpaceId = null;
      _selectedSpaceId = null;
      _selectedDoorId = null;
      _selectedConnectorId = null;
      _selectedCustomId = null;
    });
  }

  Future<void> _showError(Object error) async {
    if (mounted) {
      showSnack(context, friendlyError(error), error: true);
    }
  }

  void _onCanvasSelectSpace(MapObject? space) {
    if (_tool == IndoorCanvasTool.connectSpace) {
      if (space == null) {
        return;
      }
      final first = _connectFirstSpace;
      if (first == null) {
        setState(() => _connectFirstSpaceId = space.id);
        return;
      }
      if (first.id == space.id) {
        return;
      }
      _connectSpaces(first, space);
      return;
    }
    if (_tool != IndoorCanvasTool.select) {
      return;
    }
    setState(() {
      _selectedSpaceId = space?.id;
      _selectedDoorId = null;
      _selectedConnectorId = null;
      _selectedCustomId = null;
    });
  }

  Future<void> _connectSpaces(MapObject spaceA, MapObject spaceB) async {
    final created = await showConnectionDialog(
      context,
      editor,
      spaceA: spaceA,
      spaceB: spaceB,
    );
    if (!mounted) {
      return;
    }
    if (created != null) {
      setState(() {
        _tool = IndoorCanvasTool.select;
        _connectFirstSpaceId = null;
        _selectedSpaceId = null;
        _selectedDoorId = null;
        _selectedConnectorId = null;
      });
      showSnack(context, '已创建同层连接');
    }
  }

  void _onCanvasSelectDoor(MapObject? door) {
    if (_tool != IndoorCanvasTool.select) {
      return;
    }
    setState(() {
      _selectedDoorId = door?.id;
      _selectedSpaceId = null;
      _selectedConnectorId = null;
      _selectedCustomId = null;
    });
  }

  void _onCanvasSelectConnector(ConnectorInfo? connector) {
    if (_tool != IndoorCanvasTool.select) {
      return;
    }
    setState(() {
      _selectedConnectorId = connector?.id;
      _selectedSpaceId = null;
      _selectedDoorId = null;
      _selectedCustomId = null;
    });
  }

  void _onCanvasSelectCustom(MapObject? object) {
    if (_tool != IndoorCanvasTool.select) {
      return;
    }
    setState(() {
      _selectedCustomId = object?.id;
      _selectedSpaceId = null;
      _selectedDoorId = null;
      _selectedConnectorId = null;
    });
  }

  Future<void> _onCanvasTap(LocalPoint local) async {
    if (_tool == IndoorCanvasTool.drawCustomPoint) {
      final typeId = _draftCustomTypeId;
      if (typeId == null) {
        return;
      }
      final created = await showCustomObjectDialog(
        context,
        editor,
        objectTypeId: typeId,
        localGeometry: pointGeometry(local),
      );
      if (!mounted || created == null) {
        return;
      }
      setState(() {
        _tool = IndoorCanvasTool.select;
        _draft = <LocalPoint>[];
        _customKind = null;
        _draftCustomTypeId = null;
        _selectedCustomId = created.id;
        _selectedSpaceId = null;
        _selectedDoorId = null;
        _selectedConnectorId = null;
      });
      showSnack(context, '已创建自定义对象「${created.name}」');
      return;
    }
    if (_tool == IndoorCanvasTool.drawCustomLine ||
        _tool == IndoorCanvasTool.drawCustomArea) {
      setState(() => _draft = <LocalPoint>[..._draft, local]);
      return;
    }
    if (_tool == IndoorCanvasTool.drawSpace) {
      setState(() => _draft = <LocalPoint>[..._draft, local]);
      return;
    }
    if (_tool == IndoorCanvasTool.placeDoor) {
      final created = await showDoorDialog(context, editor, point: local);
      if (!mounted || created == null) {
        return;
      }
      setState(() {
        _tool = IndoorCanvasTool.select;
        _selectedDoorId = created.id;
        _selectedSpaceId = null;
        _selectedConnectorId = null;
      });
      showSnack(context, '已放置门');
    }
  }

  Future<void> _finishSpaceDrawing() async {
    if (_draft.length < 3) {
      return;
    }
    final created = await showSpaceDialog(
      context,
      editor,
      ring: List<LocalPoint>.of(_draft),
      initialName: '空间 ${editor.spaces.length + 1}',
    );
    if (!mounted || created == null) {
      return;
    }
    setState(() {
      _tool = IndoorCanvasTool.select;
      _draft = <LocalPoint>[];
      _selectedSpaceId = created.id;
      _selectedDoorId = null;
      _selectedConnectorId = null;
    });
    showSnack(context, '已创建空间「${created.name}」');
  }

  Future<void> _finishCustomDrawing() async {
    final typeId = _draftCustomTypeId;
    final kind = _customKind;
    if (typeId == null || kind == null) {
      return;
    }
    final minPoints = kind == 'line' ? 2 : 3;
    if (_draft.length < minPoints) {
      return;
    }
    final Map<String, dynamic> geometry = kind == 'line'
        ? lineStringGeometryFromPoints(List<LocalPoint>.of(_draft))
        : polygonGeometryFromRing(List<LocalPoint>.of(_draft));
    final created = await showCustomObjectDialog(
      context,
      editor,
      objectTypeId: typeId,
      localGeometry: geometry,
    );
    if (!mounted || created == null) {
      return;
    }
    setState(() {
      _tool = IndoorCanvasTool.select;
      _draft = <LocalPoint>[];
      _customKind = null;
      _draftCustomTypeId = null;
      _selectedCustomId = created.id;
      _selectedSpaceId = null;
      _selectedDoorId = null;
      _selectedConnectorId = null;
    });
    showSnack(context, '已创建自定义对象「${created.name}」');
  }

  Future<void> _handleRingEdited(List<LocalPoint> ring) async {
    final custom = _selectedCustom;
    if (custom != null) {
      final kind = editor.geometryKindOf(custom.objectTypeId);
      final geometry = kind == 'line'
          ? lineStringGeometryFromPoints(List<LocalPoint>.of(ring))
          : polygonGeometryFromRing(List<LocalPoint>.of(ring));
      try {
        await editor.updateCustomObjectGeometry(custom, geometry);
        if (mounted) {
          showSnack(context, '已更新自定义对象边界');
        }
      } catch (error) {
        await _showError(error);
      }
      return;
    }
    final space = _selectedSpace;
    if (space == null) {
      return;
    }
    try {
      await editor.updateSpace(space, ring: ring);
      if (mounted) {
        showSnack(context, '已更新空间边界');
      }
    } catch (error) {
      await _showError(error);
    }
  }

  Future<void> _editCustom(MapObject object) async {
    final updated = await showCustomObjectDialog(
      context,
      editor,
      objectTypeId: object.objectTypeId,
      object: object,
    );
    if (updated != null && mounted) {
      showSnack(context, '已保存自定义对象属性');
    }
  }

  Future<void> _deleteCustom(MapObject object) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '删除自定义对象',
      message: '确认删除自定义对象「${object.name}」？',
      confirmLabel: '删除',
      destructive: true,
    );
    if (!confirmed || !mounted) {
      return;
    }
    try {
      await editor.deleteObject(object);
      if (mounted) {
        setState(() {
          _selectedCustomId = null;
          _selectedSpaceId = null;
          _selectedDoorId = null;
          _selectedConnectorId = null;
        });
        showSnack(context, '自定义对象已删除');
      }
    } catch (error) {
      await _showError(error);
    }
  }

  Future<void> _editFloor(FloorInfo? floor) async {
    if (floor == null) {
      await showFloorDialog(context, editor);
      return;
    }
    await showFloorDialog(context, editor, floor: floor);
  }

  Future<void> _deleteFloor(FloorInfo floor) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '删除楼层',
      message: '确认删除楼层「${floor.name}」？楼层下存在对象、同层连接或被连接器引用时无法删除。',
      confirmLabel: '删除',
      destructive: true,
    );
    if (!confirmed || !mounted) {
      return;
    }
    try {
      await editor.deleteFloor(floor);
      if (mounted) {
        showSnack(context, '楼层已删除');
      }
    } catch (error) {
      await _showError(error);
    }
  }

  Future<void> _editBaseMap(FloorInfo floor) async {
    await showBaseMapDialog(context, editor, floor);
  }

  Future<void> _editAnchor() async {
    final floor = editor.activeFloor;
    if (floor == null) {
      return;
    }
    final updated = await showAnchorDialog(context, editor, floor);
    if (updated != null && mounted) {
      showSnack(context, '锚定已完成，重算 $updated 个对象派生几何');
    }
  }

  Future<void> _createConnector() async {
    if (editor.floors.length < 2) {
      showSnack(context, '至少需要 2 个楼层才能创建跨层连接器', error: true);
      return;
    }
    final created = await showConnectorDialog(context, editor);
    if (!mounted || created == null) {
      return;
    }
    setState(() {
      _selectedConnectorId = created.id;
      _selectedSpaceId = null;
      _selectedDoorId = null;
    });
    showSnack(context, '已创建连接器「${created.name}」');
  }

  Future<void> _editConnector(ConnectorInfo connector) async {
    await showConnectorDialog(context, editor, connector: connector);
  }

  Future<void> _deleteConnector(ConnectorInfo connector) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '删除连接器',
      message: '确认删除连接器「${connector.name}」？删除后跨层导航不再经该连接器通行。',
      confirmLabel: '删除',
      destructive: true,
    );
    if (!confirmed || !mounted) {
      return;
    }
    try {
      await editor.deleteConnector(connector);
      if (mounted) {
        setState(() => _selectedConnectorId = null);
        showSnack(context, '连接器已删除');
      }
    } catch (error) {
      await _showError(error);
    }
  }

  Future<void> _editSpace(MapObject space) async {
    final updated = await showSpaceDialog(context, editor, space: space);
    if (updated != null && mounted) {
      showSnack(context, '已保存空间属性');
    }
  }

  Future<void> _deleteSpace(MapObject space) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '删除空间',
      message: '确认删除空间「${space.name}」？如存在门或同层连接引用，需先解除引用。',
      confirmLabel: '删除',
      destructive: true,
    );
    if (!confirmed || !mounted) {
      return;
    }
    try {
      await editor.deleteObject(space);
      if (mounted) {
        setState(() {
          _selectedSpaceId = null;
          _selectedDoorId = null;
          _selectedConnectorId = null;
        });
        showSnack(context, '空间已删除');
      }
    } catch (error) {
      await _showError(error);
    }
  }

  Future<void> _editDoor(MapObject door) async {
    final updated = await showDoorDialog(context, editor, door: door);
    if (updated != null && mounted) {
      showSnack(context, '已保存门属性');
    }
  }

  Future<void> _deleteDoor(MapObject door) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '删除门',
      message: '确认删除门「${door.name}」？',
      confirmLabel: '删除',
      destructive: true,
    );
    if (!confirmed || !mounted) {
      return;
    }
    try {
      await editor.deleteObject(door);
      if (mounted) {
        setState(() {
          _selectedDoorId = null;
          _selectedSpaceId = null;
          _selectedConnectorId = null;
        });
        showSnack(context, '门已删除');
      }
    } catch (error) {
      await _showError(error);
    }
  }

  Future<void> _toggleConnection(ConnectionInfo connection, bool value) async {
    try {
      await editor.updateConnection(connection, isOpen: value);
    } catch (error) {
      await _showError(error);
    }
  }

  Future<void> _deleteConnection(ConnectionInfo connection) async {
    try {
      await editor.deleteConnection(connection.id);
      if (mounted) {
        showSnack(context, '同层连接已删除');
      }
    } catch (error) {
      await _showError(error);
    }
  }

  String _spaceName(String? spaceId) {
    if (spaceId == null) {
      return '无';
    }
    for (final space in editor.spaces) {
      if (space.id == spaceId) {
        return space.name;
      }
    }
    return '未知空间';
  }

  @override
  Widget build(BuildContext context) {
    final floor = editor.activeFloor;
    final contents = <Widget>[
      _buildFloorStrip(context),
      const SizedBox(height: 8),
      if (floor == null)
        Expanded(
          child: Card(
            child: EmptyState(
              icon: Icons.stairs_outlined,
              title: '还没有楼层',
              subtitle: '先新建一个楼层（如 1F），再在二维平面中绘制空间、门与连接',
              action: FilledButton.icon(
                key: const Key('empty_new_floor_button'),
                onPressed: () => _editFloor(null),
                icon: const Icon(Icons.add, size: 18),
                label: const Text('新建楼层'),
              ),
            ),
          ),
        )
      else ...[
        _buildToolbar(context),
        const SizedBox(height: 8),
        Expanded(
          child: LayoutBuilder(
            builder: (context, constraints) {
              final wide = constraints.maxWidth >= 920;
              final canvas = _buildCanvas(context, floor);
              final panel = Card(
                clipBehavior: Clip.antiAlias,
                child: _buildSidePanel(context),
              );
              if (wide) {
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Expanded(child: canvas),
                    const SizedBox(width: 12),
                    SizedBox(width: 340, child: panel),
                  ],
                );
              }
              return Column(
                children: [
                  Expanded(child: canvas),
                  const SizedBox(height: 8),
                  SizedBox(height: 280, child: panel),
                ],
              );
            },
          ),
        ),
      ],
    ];
    return Stack(
      children: [
        Padding(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: contents,
          ),
        ),
        if (editor.loading)
          const Positioned(
            top: 0,
            left: 0,
            right: 0,
            child: LinearProgressIndicator(minHeight: 3),
          ),
      ],
    );
  }

  Widget _buildFloorStrip(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final floors = editor.floors;
    final active = editor.activeFloor;
    return SizedBox(
      height: 44,
      child: Row(
        children: [
          Expanded(
            child: floors.isEmpty
                ? Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      '暂无楼层',
                      style: TextStyle(color: scheme.onSurfaceVariant),
                    ),
                  )
                : ListView.separated(
                    scrollDirection: Axis.horizontal,
                    itemCount: floors.length,
                    separatorBuilder: (_, _) => const SizedBox(width: 8),
                    itemBuilder: (context, index) {
                      final floor = floors[index];
                      final selected = floor.id == editor.activeFloorId;
                      return ChoiceChip(
                        key: Key('floor_chip_${floor.levelIndex}'),
                        label: Text('${floor.name}（${floor.levelIndex}）'),
                        selected: selected,
                        onSelected: (_) {
                          if (!selected) {
                            setState(() {
                              _selectedSpaceId = null;
                              _selectedDoorId = null;
                              _selectedConnectorId = null;
                              _draft = <LocalPoint>[];
                              _connectFirstSpaceId = null;
                            });
                            editor.selectFloor(floor.id).catchError((Object error) {
                              _showError(error);
                            });
                          }
                        },
                      );
                    },
                  ),
          ),
          const SizedBox(width: 8),
          if (active != null) ...[
            Text(
              active.planeWidthM != null && active.planeHeightM != null
                  ? '${active.planeWidthM!.toStringAsFixed(0)}×${active.planeHeightM!.toStringAsFixed(0)} m'
                  : '未设平面尺寸',
              style: TextStyle(fontSize: 11, color: scheme.onSurfaceVariant),
            ),
            const SizedBox(width: 4),
            IconButton(
              key: const Key('edit_floor_button'),
              tooltip: '编辑楼层',
              onPressed: () => _editFloor(active),
              icon: const Icon(Icons.edit_outlined, size: 20),
            ),
            IconButton(
              key: const Key('base_map_button'),
              tooltip: active.baseAttachmentId != null ? '楼层底图（已绑定）' : '楼层底图',
              onPressed: () => _editBaseMap(active),
              icon: Icon(
                active.baseAttachmentId != null
                    ? Icons.image
                    : Icons.image_outlined,
                size: 20,
              ),
            ),
            IconButton(
              key: const Key('anchor_button'),
              tooltip: '楼层锚定',
              onPressed: _editAnchor,
              icon: const Icon(Icons.my_location, size: 20),
            ),
            IconButton(
              key: const Key('delete_floor_button'),
              tooltip: '删除楼层',
              onPressed: () => _deleteFloor(active),
              icon: const Icon(Icons.delete_outline, size: 20),
            ),
          ],
          const SizedBox(width: 4),
          FilledButton.tonalIcon(
            key: const Key('new_floor_button'),
            onPressed: () => _editFloor(null),
            icon: const Icon(Icons.add, size: 18),
            label: const Text('新建楼层'),
          ),
        ],
      ),
    );
  }

  Widget _buildToolbar(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    Widget toolChip(String key, IndoorCanvasTool tool, IconData icon, String label) {
      final selected = _tool == tool;
      return ChoiceChip(
        key: Key(key),
        selected: selected,
        avatar: Icon(icon, size: 16),
        label: Text(label),
        onSelected: (_) => _setTool(tool),
      );
    }

    Widget customChip(String key, String kind, IconData icon, String label) {
      final selected = _customKind == kind;
      return ChoiceChip(
        key: Key(key),
        selected: selected,
        avatar: Icon(icon, size: 16),
        label: Text(label),
        onSelected: (_) => _startCustomDraw(kind),
      );
    }

    final extras = <Widget>[];
    if (_tool == IndoorCanvasTool.drawSpace) {
      extras.addAll([
        Text(
          '顶点 ${_draft.length}（≥3 可完成）',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
        OutlinedButton(
          key: const Key('undo_draft_button'),
          onPressed: _draft.isEmpty
              ? null
              : () => setState(() {
                  _draft = _draft.sublist(0, _draft.length - 1);
                }),
          child: const Text('撤销上一点'),
        ),
        FilledButton(
          key: const Key('finish_drawing_button'),
          onPressed: _draft.length >= 3 ? _finishSpaceDrawing : null,
          child: const Text('完成空间'),
        ),
        TextButton(
          key: const Key('cancel_draft_button'),
          onPressed: () => _setTool(IndoorCanvasTool.select),
          child: const Text('取消'),
        ),
      ]);
    } else if (_tool == IndoorCanvasTool.connectSpace) {
      final first = _connectFirstSpace;
      extras.addAll([
        Text(
          first == null ? '依次点击两个空间以创建同层连接' : '已选起点：${first.name}，请点击第二个空间',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
        TextButton(
          onPressed: () => setState(() => _connectFirstSpaceId = null),
          child: const Text('重选起点'),
        ),
        TextButton(
          onPressed: () => _setTool(IndoorCanvasTool.select),
          child: const Text('取消'),
        ),
      ]);
    } else if (_tool == IndoorCanvasTool.placeDoor) {
      extras.addAll([
        Text(
          '点击画布放置门的位置',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
        TextButton(
          onPressed: () => _setTool(IndoorCanvasTool.select),
          child: const Text('取消'),
        ),
      ]);
    } else if (_tool == IndoorCanvasTool.drawCustomPoint) {
      extras.addAll([
        Text(
          '点击画布放置自定义点的位置',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
        TextButton(
          onPressed: () => _setTool(IndoorCanvasTool.select),
          child: const Text('取消'),
        ),
      ]);
    } else if (_tool == IndoorCanvasTool.drawCustomLine ||
        _tool == IndoorCanvasTool.drawCustomArea) {
      final minPoints = _tool == IndoorCanvasTool.drawCustomLine ? 2 : 3;
      extras.addAll([
        Text(
          '顶点 ${_draft.length}（≥$minPoints 可完成）',
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
        OutlinedButton(
          key: const Key('custom_undo_draft_button'),
          onPressed: _draft.isEmpty
              ? null
              : () => setState(() {
                  _draft = _draft.sublist(0, _draft.length - 1);
                }),
          child: const Text('撤销上一点'),
        ),
        FilledButton(
          key: const Key('custom_finish_drawing_button'),
          onPressed: _draft.length >= minPoints ? _finishCustomDrawing : null,
          child: const Text('完成对象'),
        ),
        TextButton(
          key: const Key('custom_cancel_draft_button'),
          onPressed: () => _setTool(IndoorCanvasTool.select),
          child: const Text('取消'),
        ),
      ]);
    } else {
      extras.add(
        Text(
          _cursor == null
              ? '移动鼠标查看坐标 · 拖动平移 · 滚轮缩放'
              : '坐标 x=${_cursor!.x.toStringAsFixed(2)} m, y=${_cursor!.y.toStringAsFixed(2)} m',
          key: const Key('cursor_coord_label'),
          style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
        ),
      );
    }
    return Wrap(
      spacing: 8,
      runSpacing: 6,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        toolChip('tool_select', IndoorCanvasTool.select, Icons.near_me_outlined, '选择'),
        toolChip('tool_space', IndoorCanvasTool.drawSpace, Icons.pentagon_outlined, '绘制空间'),
        toolChip('tool_door', IndoorCanvasTool.placeDoor, Icons.door_front_door_outlined, '放置门'),
        toolChip('tool_connect', IndoorCanvasTool.connectSpace, Icons.link, '连接空间'),
        customChip('tool_custom_point', 'point', Icons.place_outlined, '绘制点'),
        customChip('tool_custom_line', 'line', Icons.polyline_outlined, '绘制线'),
        customChip('tool_custom_area', 'polygon', Icons.select_all_outlined, '绘制区域'),
        const SizedBox(width: 4),
        ...extras,
      ],
    );
  }

  Widget _buildCanvas(BuildContext context, FloorInfo floor) {
    final selectedSpace = _selectedSpace;
    final editableRing = _editableRing;
    return Card(
      clipBehavior: Clip.antiAlias,
      child: Stack(
        children: [
          Positioned.fill(
            child: IndoorCanvas(
              key: const Key('indoor_canvas'),
              floor: floor,
              spaces: editor.spaces,
              doors: editor.doors,
              connections: editor.connections,
              connectors: editor.connectors,
              baseMapPlacement: editor.activeBaseMapPlacement,
              baseMapImage: editor.baseMapImage,
              customObjects: editor.customObjects,
              selectedCustomId: _selectedCustomId,
              onSelectCustom: _onCanvasSelectCustom,
              tool: _tool,
              selectedSpaceId: selectedSpace?.id,
              selectedDoorId: _selectedDoor?.id,
              selectedConnectorId: _selectedConnector?.id,
              editableRing: editableRing,
              draft: _draft,
              onSelectSpace: _onCanvasSelectSpace,
              onSelectDoor: _onCanvasSelectDoor,
              onSelectConnector: _onCanvasSelectConnector,
              onCanvasTap: _onCanvasTap,
              onRingEdited: _handleRingEdited,
              onCursorChanged: (point) {
                if (_tool == IndoorCanvasTool.select && point != _cursor) {
                  setState(() => _cursor = point);
                }
              },
            ),
          ),
          if (editor.loadingFloor)
            const Positioned(
              top: 0,
              left: 0,
              right: 0,
              child: LinearProgressIndicator(minHeight: 2),
            ),
          if (_tool == IndoorCanvasTool.drawSpace && _draft.isEmpty)
            Positioned(
              top: 10,
              left: 10,
              right: 10,
              child: Align(
                alignment: Alignment.topLeft,
                child: Material(
                  color: Theme.of(context).colorScheme.primaryContainer,
                  borderRadius: BorderRadius.circular(16),
                  child: const Padding(
                    padding: EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                    child: Text(
                      '点击画布添加多边形顶点，至少 3 点后点击「完成空间」',
                      style: TextStyle(fontSize: 11),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildSidePanel(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final selectedSpace = _selectedSpace;
    final selectedDoor = _selectedDoor;
    final selectedConnector = _selectedConnector;
    final spaces = editor.spaces;
    final doors = editor.doors;
    final connections = editor.connections;
    final connectors = editor.connectors;
    final customObjects = editor.customObjects;
    final selectedCustom = _selectedCustom;
    final children = <Widget>[];

    if (selectedSpace != null) {
      children.addAll([
        _panelTitle(context, '空间详情', trailing: IconButton(
          tooltip: '关闭详情',
          visualDensity: VisualDensity.compact,
          icon: const Icon(Icons.close, size: 18),
          onPressed: () => setState(() => _selectedSpaceId = null),
        )),
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                selectedSpace.name,
                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                '类型：${spaceTypeLabel(spaceTypeOf(selectedSpace))}'
                '${spaceAreaOf(selectedSpace) != null ? ' · 面积 ${spaceAreaOf(selectedSpace)!.toStringAsFixed(2)} ㎡' : ''}'
                ' · v${selectedSpace.version}',
                style: const TextStyle(fontSize: 12),
              ),
              const SizedBox(height: 2),
              Text(
                '拖动顶点可调整边界（单环多边形）',
                style: TextStyle(fontSize: 11, color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  OutlinedButton.icon(
                    key: const Key('edit_space_button'),
                    onPressed: () => _editSpace(selectedSpace),
                    icon: const Icon(Icons.edit_outlined, size: 16),
                    label: const Text('编辑'),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton.icon(
                    key: const Key('delete_space_button'),
                    onPressed: () => _deleteSpace(selectedSpace),
                    icon: const Icon(Icons.delete_outline, size: 16),
                    label: const Text('删除'),
                  ),
                ],
              ),
            ],
          ),
        ),
        const Divider(height: 1),
      ]);
    }

    if (selectedDoor != null) {
      children.addAll([
        _panelTitle(context, '门详情', trailing: IconButton(
          tooltip: '关闭详情',
          visualDensity: VisualDensity.compact,
          icon: const Icon(Icons.close, size: 18),
          onPressed: () => setState(() => _selectedDoorId = null),
        )),
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                selectedDoor.name,
                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                '${doorIsEntranceOf(selectedDoor) ? '建筑入口' : '普通门'} · '
                '状态：${openingStatusLabel(doorOpeningStatusOf(selectedDoor))} · v${selectedDoor.version}',
                style: const TextStyle(fontSize: 12),
              ),
              const SizedBox(height: 2),
              Text(
                '空间 A：${_spaceName(doorSpaceAIdOf(selectedDoor))} · 空间 B：${_spaceName(doorSpaceBIdOf(selectedDoor))}',
                style: TextStyle(fontSize: 11, color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  OutlinedButton.icon(
                    key: const Key('edit_door_button'),
                    onPressed: () => _editDoor(selectedDoor),
                    icon: const Icon(Icons.edit_outlined, size: 16),
                    label: const Text('编辑'),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton.icon(
                    key: const Key('delete_door_button'),
                    onPressed: () => _deleteDoor(selectedDoor),
                    icon: const Icon(Icons.delete_outline, size: 16),
                    label: const Text('删除'),
                  ),
                ],
              ),
            ],
          ),
        ),
        const Divider(height: 1),
      ]);
    }

    if (selectedConnector != null) {
      final conn = selectedConnector;
      children.addAll([
        _panelTitle(context, '连接器详情', trailing: IconButton(
          tooltip: '关闭详情',
          visualDensity: VisualDensity.compact,
          icon: const Icon(Icons.close, size: 18),
          onPressed: () => setState(() => _selectedConnectorId = null),
        )),
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                conn.name,
                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                '${connectorTypeLabel(conn.connectorType)} · 楼层 ${conn.floorIds.join(' / ')} · '
                '${conn.isOpen ? '开放' : '关闭'} · ${conn.accessible ? '无障碍' : '非无障碍'} · v${conn.version}',
                style: const TextStyle(fontSize: 12),
              ),
              const SizedBox(height: 2),
              Text(
                '方向：${conn.bidirectional ? '双向' : '单向（首层→末层）'} · 核验：${_verifiedLabel(conn.verifiedStatus)}',
                style: TextStyle(fontSize: 11, color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  OutlinedButton.icon(
                    key: const Key('edit_connector_button'),
                    onPressed: () => _editConnector(conn),
                    icon: const Icon(Icons.edit_outlined, size: 16),
                    label: const Text('编辑'),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton.icon(
                    key: const Key('delete_connector_button'),
                    onPressed: () => _deleteConnector(conn),
                    icon: const Icon(Icons.delete_outline, size: 16),
                    label: const Text('删除'),
                  ),
                ],
              ),
            ],
          ),
        ),
        const Divider(height: 1),
      ]);
    }

    if (selectedCustom != null) {
      final kind = editor.geometryKindOf(selectedCustom.objectTypeId);
      children.addAll([
        _panelTitle(context, '自定义对象详情', trailing: IconButton(
          tooltip: '关闭详情',
          visualDensity: VisualDensity.compact,
          icon: const Icon(Icons.close, size: 18),
          onPressed: () => setState(() => _selectedCustomId = null),
        )),
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                selectedCustom.name,
                style: Theme.of(context).textTheme.titleSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 4),
              Text(
                '类型：${editor.customTypeName(selectedCustom.objectTypeId) ?? '自定义'}'
                ' · ${_customGeometryLabel(kind)} · v${selectedCustom.version}',
                style: const TextStyle(fontSize: 12),
              ),
              if (kind != 'point') ...[
                const SizedBox(height: 2),
                Text(
                  '拖动顶点可调整边界',
                  style: TextStyle(fontSize: 11, color: scheme.onSurfaceVariant),
                ),
              ],
              const SizedBox(height: 8),
              Row(
                children: [
                  OutlinedButton.icon(
                    key: const Key('edit_custom_button'),
                    onPressed: () => _editCustom(selectedCustom),
                    icon: const Icon(Icons.edit_outlined, size: 16),
                    label: const Text('编辑'),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton.icon(
                    key: const Key('delete_custom_button'),
                    onPressed: () => _deleteCustom(selectedCustom),
                    icon: const Icon(Icons.delete_outline, size: 16),
                    label: const Text('删除'),
                  ),
                ],
              ),
            ],
          ),
        ),
        const Divider(height: 1),
      ]);
    }

    children.addAll([
      _panelTitle(context, '空间', count: spaces.length),
      if (spaces.isEmpty)
        _emptyRow('暂无空间，选择「绘制空间」后在画布上绘制')
      else
        for (final space in spaces)
          ListTile(
            key: Key('space_tile_${space.id}'),
            dense: true,
            visualDensity: VisualDensity.compact,
            leading: Icon(
              Icons.pentagon_outlined,
              size: 18,
              color: space.id == _selectedSpaceId
                  ? const Color(0xFFFF8F00)
                  : scheme.primary,
            ),
            title: Text(space.name, overflow: TextOverflow.ellipsis),
            subtitle: Text(
              '${spaceTypeLabel(spaceTypeOf(space))}'
              '${spaceAreaOf(space) != null ? ' · ${spaceAreaOf(space)!.toStringAsFixed(1)} ㎡' : ''}'
              ' · v${space.version}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 11),
            ),
            trailing: space.id == _connectFirstSpaceId
                ? const Chip(label: Text('连接起点', style: TextStyle(fontSize: 10)))
                : null,
            onTap: () => _onCanvasSelectSpace(space),
          ),
      _panelTitle(context, '门', count: doors.length),
      if (doors.isEmpty)
        _emptyRow('暂无门，选择「放置门」后在画布上点击落点')
      else
        for (final door in doors)
          ListTile(
            key: Key('door_tile_${door.id}'),
            dense: true,
            visualDensity: VisualDensity.compact,
            leading: Icon(
              doorIsEntranceOf(door)
                  ? Icons.door_front_door
                  : Icons.sensor_door_outlined,
              size: 18,
              color: doorIsEntranceOf(door)
                  ? const Color(0xFFEF6C00)
                  : const Color(0xFF1565C0),
            ),
            title: Text(door.name, overflow: TextOverflow.ellipsis),
            subtitle: Text(
              '${doorIsEntranceOf(door) ? '入口' : '门'} · ${openingStatusLabel(doorOpeningStatusOf(door))} · v${door.version}',
              style: const TextStyle(fontSize: 11),
            ),
            onTap: () => _onCanvasSelectDoor(door),
          ),
      _panelTitle(context, '自定义对象', count: customObjects.length),
      if (customObjects.isEmpty)
        _emptyRow('暂无自定义对象，选择「绘制点 / 线 / 区域」后在画布上绘制')
      else
        for (final object in customObjects)
          ListTile(
            key: Key('custom_tile_${object.id}'),
            dense: true,
            visualDensity: VisualDensity.compact,
            leading: Icon(
              _customObjectIcon(editor.geometryKindOf(object.objectTypeId)),
              size: 18,
              color: object.id == _selectedCustomId
                  ? const Color(0xFFFF8F00)
                  : const Color(0xFFC2185B),
            ),
            title: Text(object.name, overflow: TextOverflow.ellipsis),
            subtitle: Text(
              '${editor.customTypeName(object.objectTypeId) ?? '自定义'}'
              ' · ${_customGeometryLabel(editor.geometryKindOf(object.objectTypeId))}'
              ' · v${object.version}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 11),
            ),
            onTap: () => _onCanvasSelectCustom(object),
          ),
      _panelTitle(context, '同层连接', count: connections.length),
      if (connections.isEmpty)
        _emptyRow('暂无连接，选择「连接空间」后依次点击两个空间')
      else
        for (final connection in connections)
          ListTile(
            key: Key('connection_tile_${connection.id}'),
            dense: true,
            visualDensity: VisualDensity.compact,
            leading: Icon(
              connection.isOpen ? Icons.link : Icons.link_off,
              size: 18,
              color: connection.isOpen
                  ? const Color(0xFF2E7D32)
                  : scheme.outline,
            ),
            title: Text(
              '${_spaceName(connection.spaceAId)} ↔ ${_spaceName(connection.spaceBId)}',
              overflow: TextOverflow.ellipsis,
            ),
            subtitle: Text(
              '${connectionTypeLabel(connection.connectionType)} · ${connection.isOpen ? '开放' : '关闭'}',
              style: const TextStyle(fontSize: 11),
            ),
            trailing: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Switch(
                  key: Key('connection_switch_${connection.id}'),
                  value: connection.isOpen,
                  onChanged: (value) => _toggleConnection(connection, value),
                ),
                IconButton(
                  key: Key('delete_connection_${connection.id}'),
                  tooltip: '删除连接',
                  visualDensity: VisualDensity.compact,
                  icon: const Icon(Icons.delete_outline, size: 18),
                  onPressed: () => _deleteConnection(connection),
                ),
              ],
            ),
          ),
      _panelTitle(
        context,
        '连接器',
        count: connectors.length,
        trailing: TextButton.icon(
          key: const Key('new_connector_button'),
          onPressed: _createConnector,
          icon: const Icon(Icons.add, size: 16),
          label: const Text('新建连接器'),
        ),
      ),
      if (connectors.isEmpty)
        _emptyRow('暂无跨层连接器；至少 2 个楼层后可新建楼梯/电梯/扶梯/坡道')
      else
        for (final connector in connectors)
          ListTile(
            key: Key('connector_tile_${connector.id}'),
            dense: true,
            visualDensity: VisualDensity.compact,
            leading: Icon(
              Icons.swap_vert,
              size: 18,
              color: connector.id == _selectedConnectorId
                  ? const Color(0xFFFF8F00)
                  : const Color(0xFF6A1B9A),
            ),
            title: Text(connector.name, overflow: TextOverflow.ellipsis),
            subtitle: Text(
              '${connectorTypeLabel(connector.connectorType)} · 楼层 ${connector.floorIds.join('/')} · '
              '${connector.isOpen ? '开放' : '关闭'} · v${connector.version}',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(fontSize: 11),
            ),
            onTap: () => _onCanvasSelectConnector(connector),
          ),
      const SizedBox(height: 12),
    ]);

    return ListView(
      padding: EdgeInsets.zero,
      children: children,
    );
  }

  String _verifiedLabel(String value) {
    switch (value) {
      case 'field_verified':
        return '现场核验';
      case 'platform_verified':
        return '平台核验';
      case 'unverified':
      default:
        return '未核验';
    }
  }

  Widget _panelTitle(
    BuildContext context,
    String title, {
    int? count,
    Widget? trailing,
  }) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: EdgeInsets.fromLTRB(12, 8, trailing == null ? 12 : 4, 2),
      child: Row(
        children: [
          Text(
            title,
            style: Theme.of(context).textTheme.titleSmall?.copyWith(
              fontWeight: FontWeight.w700,
            ),
          ),
          if (count != null) ...[
            const SizedBox(width: 6),
            Text(
              '$count',
              style: TextStyle(fontSize: 12, color: scheme.outline),
            ),
          ],
          const Spacer(),
          ?trailing,
        ],
      ),
    );
  }

  Widget _emptyRow(String text) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 2, 12, 8),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 12,
          color: Theme.of(context).colorScheme.onSurfaceVariant,
        ),
      ),
    );
  }
}
