import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/geo_utils.dart';
import 'package:geozone_frontend/models/object_type.dart';
import 'package:geozone_frontend/state/app_state.dart';

/// 新建地图项目对话框（选择可编辑空间 + 名称/描述）。
Future<void> showCreateProjectDialog(BuildContext context) {
  return showDialog<void>(
    context: context,
    builder: (_) => const _CreateProjectDialog(),
  );
}

class _CreateProjectDialog extends StatefulWidget {
  const _CreateProjectDialog();

  @override
  State<_CreateProjectDialog> createState() => _CreateProjectDialogState();
}

class _CreateProjectDialogState extends State<_CreateProjectDialog> {
  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _descriptionController = TextEditingController();
  bool _busy = false;
  bool _initialized = false;
  String? _error;
  String? _workspaceId;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_initialized) {
      final state = AppScope.read(context);
      final editable = state.editableWorkspaces;
      final current = state.selectedWorkspaceId;
      _workspaceId = editable.any((workspace) => workspace.id == current)
          ? current
          : (editable.isNotEmpty ? editable.first.id : null);
      _initialized = true;
    }
  }

  @override
  void dispose() {
    _nameController.dispose();
    _descriptionController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _nameController.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入项目名称');
      return;
    }
    final workspaceId = _workspaceId;
    if (workspaceId == null) {
      setState(() => _error = '没有可用的工作空间');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await AppScope.read(context).createProject(
        workspaceId: workspaceId,
        name: name,
        description: _descriptionController.text,
      );
      if (!mounted) {
        return;
      }
      Navigator.of(context).pop();
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = friendlyError(error);
        _busy = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = AppScope.of(context);
    final editable = state.editableWorkspaces;
    final scheme = Theme.of(context).colorScheme;
    return AlertDialog(
      title: const Text('新建地图项目'),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (editable.isEmpty)
                Text(
                  '当前没有可创建项目的空间（需要空间所有者或编辑者角色）',
                  style: TextStyle(color: scheme.error),
                )
              else if (editable.length > 1)
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: InputDecorator(
                    decoration: const InputDecoration(labelText: '工作空间'),
                    child: DropdownButtonHideUnderline(
                      child: DropdownButton<String>(
                        value: editable.any((w) => w.id == _workspaceId)
                            ? _workspaceId
                            : editable.first.id,
                        isExpanded: true,
                        items: editable
                            .map(
                              (workspace) => DropdownMenuItem<String>(
                                value: workspace.id,
                                child: Text(
                                  workspace.isPersonal
                                      ? '${workspace.name}（个人）'
                                      : workspace.name,
                                  overflow: TextOverflow.ellipsis,
                                ),
                              ),
                            )
                            .toList(),
                        onChanged: (value) =>
                            setState(() => _workspaceId = value),
                      ),
                    ),
                  ),
                )
              else
                Padding(
                  padding: const EdgeInsets.only(bottom: 12),
                  child: InputDecorator(
                    decoration: const InputDecoration(labelText: '工作空间'),
                    child: Text(editable.first.name),
                  ),
                ),
              TextField(
                key: const Key('project_name_field'),
                controller: _nameController,
                autofocus: true,
                maxLength: 64,
                decoration: const InputDecoration(
                  labelText: '项目名称',
                  counterText: '',
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _descriptionController,
                maxLines: 2,
                decoration: const InputDecoration(labelText: '描述（可选）'),
              ),
              if (_error != null) ...[
                const SizedBox(height: 12),
                Text(_error!, style: TextStyle(color: scheme.error)),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('project_create_submit'),
          onPressed: _busy || editable.isEmpty ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Text('创建'),
        ),
      ],
    );
  }
}

/// 新建对象对话框：地图落点 + 对象类型 + 名称（类型缺失时可内联快速创建）。
Future<void> showCreateObjectDialog(
  BuildContext context, {
  required LatLng anchor,
}) {
  return showDialog<void>(
    context: context,
    builder: (_) => _CreateObjectDialog(anchor: anchor),
  );
}

class _CreateObjectDialog extends StatefulWidget {
  const _CreateObjectDialog({required this.anchor});

  final LatLng anchor;

  @override
  State<_CreateObjectDialog> createState() => _CreateObjectDialogState();
}

class _CreateObjectDialogState extends State<_CreateObjectDialog> {
  final TextEditingController _nameController = TextEditingController();
  final TextEditingController _quickCodeController = TextEditingController(
    text: 'poi',
  );
  final TextEditingController _quickNameController = TextEditingController(
    text: '地点',
  );
  late final TextEditingController _latController;
  late final TextEditingController _lngController;
  String? _typeId;
  String _layerId = '';
  String _quickKind = 'point';
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _latController = TextEditingController(
      text: widget.anchor.lat.toStringAsFixed(6),
    );
    _lngController = TextEditingController(
      text: widget.anchor.lng.toStringAsFixed(6),
    );
  }

  @override
  void dispose() {
    _nameController.dispose();
    _quickCodeController.dispose();
    _quickNameController.dispose();
    _latController.dispose();
    _lngController.dispose();
    super.dispose();
  }

  ObjectType? _resolvedType(AppState state) {
    for (final type in state.allObjectTypes) {
      if (type.id == _typeId) {
        return type;
      }
    }
    return state.allObjectTypes.isEmpty ? null : state.allObjectTypes.first;
  }

  Future<void> _submit() async {
    final state = AppScope.read(context);
    final name = _nameController.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入对象名称');
      return;
    }
    final lat = double.tryParse(_latController.text.trim());
    final lng = double.tryParse(_lngController.text.trim());
    if (lat == null ||
        lat < -90 ||
        lat > 90 ||
        lng == null ||
        lng < -180 ||
        lng > 180) {
      setState(() => _error = '请输入合法的 WGS84 经纬度（纬度 -90~90，经度 -180~180）');
      return;
    }
    final needsQuickType = state.allObjectTypes.isEmpty;
    if (needsQuickType) {
      if (_quickCodeController.text.trim().isEmpty ||
          _quickNameController.text.trim().isEmpty) {
        setState(() => _error = '请填写对象类型编码与名称');
        return;
      }
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final type =
          _resolvedType(state) ??
          await state.createObjectType(
            code: _quickCodeController.text.trim(),
            name: _quickNameController.text.trim(),
            geometryKind: _quickKind,
          );
      final geometry = quickGeometryFor(
        type.geometryKind,
        LatLng(lat, lng),
      );
      await state.createObject(
        name: name,
        objectTypeId: type.id,
        geometry: geometry,
        layerId: _layerId.isEmpty ? null : _layerId,
      );
      if (!mounted) {
        return;
      }
      Navigator.of(context).pop();
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = friendlyError(error);
        _busy = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = AppScope.of(context);
    final types = state.allObjectTypes;
    final resolvedType = _resolvedType(state);
    final scheme = Theme.of(context).colorScheme;
    return AlertDialog(
      title: const Text('新建地图对象'),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (types.isEmpty) ...[
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: scheme.primaryContainer.withValues(alpha: 0.45),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: const Text(
                    '当前项目还没有对象类型，将先创建一个基础类型，再在该位置生成对象。',
                    style: TextStyle(fontSize: 12),
                  ),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        key: const Key('quick_type_code'),
                        controller: _quickCodeController,
                        decoration: const InputDecoration(
                          labelText: '类型编码',
                          helperText: '字母开头，如 poi',
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: TextField(
                        key: const Key('quick_type_name'),
                        controller: _quickNameController,
                        decoration: const InputDecoration(labelText: '类型名称'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                InputDecorator(
                  decoration: const InputDecoration(labelText: '几何类型'),
                  child: DropdownButtonHideUnderline(
                    child: DropdownButton<String>(
                      value: _quickKind,
                      isExpanded: true,
                      items: const [
                        DropdownMenuItem(value: 'point', child: Text('点（Point）')),
                        DropdownMenuItem(value: 'line', child: Text('线（Line）')),
                        DropdownMenuItem(
                          value: 'polygon',
                          child: Text('面（Polygon）'),
                        ),
                      ],
                      onChanged: (value) =>
                          setState(() => _quickKind = value ?? 'point'),
                    ),
                  ),
                ),
              ] else ...[
                InputDecorator(
                  decoration: const InputDecoration(labelText: '对象类型'),
                  child: DropdownButtonHideUnderline(
                    child: DropdownButton<String>(
                      key: const Key('object_type_dropdown'),
                      value: resolvedType?.id,
                      isExpanded: true,
                      items: types
                          .map(
                            (type) => DropdownMenuItem<String>(
                              value: type.id,
                              child: Text(
                                type.isPlatform
                                    ? '${type.name}（平台）'
                                    : type.name,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          )
                          .toList(),
                      onChanged: (value) => setState(() => _typeId = value),
                    ),
                  ),
                ),
                const SizedBox(height: 12),
              ],
              TextField(
                key: const Key('object_name_field'),
                controller: _nameController,
                autofocus: types.isEmpty,
                maxLength: 128,
                decoration: const InputDecoration(
                  labelText: '对象名称',
                  counterText: '',
                ),
              ),
              const SizedBox(height: 12),
              if (state.layers.isNotEmpty) ...[
                InputDecorator(
                  decoration: const InputDecoration(labelText: '所属图层（可选）'),
                  child: DropdownButtonHideUnderline(
                    child: DropdownButton<String>(
                      value: state.layers.any((layer) => layer.id == _layerId)
                          ? _layerId
                          : '',
                      isExpanded: true,
                      items: [
                        const DropdownMenuItem<String>(
                          value: '',
                          child: Text('无图层'),
                        ),
                        ...state.layers.map(
                          (layer) => DropdownMenuItem<String>(
                            value: layer.id,
                            child: Text(layer.name),
                          ),
                        ),
                      ],
                      onChanged: (value) =>
                          setState(() => _layerId = value ?? ''),
                    ),
                  ),
                ),
                const SizedBox(height: 12),
              ],
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      key: const Key('object_lat_field'),
                      controller: _latController,
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                        signed: true,
                      ),
                      decoration: const InputDecoration(labelText: '纬度 lat'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: TextField(
                      key: const Key('object_lng_field'),
                      controller: _lngController,
                      keyboardType: const TextInputType.numberWithOptions(
                        decimal: true,
                        signed: true,
                      ),
                      decoration: const InputDecoration(labelText: '经度 lng'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                '坐标为 WGS84；线/面类型会以该点附近自动生成示例几何。',
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
              ),
              if (_error != null) ...[
                const SizedBox(height: 10),
                Text(_error!, style: TextStyle(color: scheme.error)),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('object_create_submit'),
          onPressed: _busy ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Text('创建'),
        ),
      ],
    );
  }
}

/// 新建图层对话框。
Future<void> showCreateLayerDialog(BuildContext context) {
  return showDialog<void>(
    context: context,
    builder: (_) => const _CreateLayerDialog(),
  );
}

class _CreateLayerDialog extends StatefulWidget {
  const _CreateLayerDialog();

  @override
  State<_CreateLayerDialog> createState() => _CreateLayerDialogState();
}

class _CreateLayerDialogState extends State<_CreateLayerDialog> {
  final TextEditingController _nameController = TextEditingController();
  bool _defaultVisible = true;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _nameController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _nameController.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入图层名称');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await AppScope.read(context).createLayer(
        name: name,
        defaultVisible: _defaultVisible,
      );
      if (!mounted) {
        return;
      }
      Navigator.of(context).pop();
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = friendlyError(error);
        _busy = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('新建图层'),
      content: SizedBox(
        width: 380,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              key: const Key('layer_name_field'),
              controller: _nameController,
              autofocus: true,
              maxLength: 64,
              decoration: const InputDecoration(
                labelText: '图层名称',
                counterText: '',
              ),
            ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('默认可见'),
              value: _defaultVisible,
              onChanged: (value) => setState(() => _defaultVisible = value),
            ),
            if (_error != null)
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('layer_create_submit'),
          onPressed: _busy ? null : _submit,
          child: const Text('创建'),
        ),
      ],
    );
  }
}

/// 新建团队空间对话框。
Future<void> showCreateTeamWorkspaceDialog(BuildContext context) {
  return showDialog<void>(
    context: context,
    builder: (_) => const _CreateTeamWorkspaceDialog(),
  );
}

class _CreateTeamWorkspaceDialog extends StatefulWidget {
  const _CreateTeamWorkspaceDialog();

  @override
  State<_CreateTeamWorkspaceDialog> createState() =>
      _CreateTeamWorkspaceDialogState();
}

class _CreateTeamWorkspaceDialogState
    extends State<_CreateTeamWorkspaceDialog> {
  final TextEditingController _nameController = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _nameController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _nameController.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入团队空间名称');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await AppScope.read(context).createTeamWorkspace(name);
      if (mounted) {
        Navigator.of(context).pop();
      }
    } catch (error) {
      if (!mounted) {
        return;
      }
      setState(() {
        _error = friendlyError(error);
        _busy = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('创建团队空间'),
      content: SizedBox(
        width: 380,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            TextField(
              key: const Key('workspace_name_field'),
              controller: _nameController,
              autofocus: true,
              maxLength: 64,
              decoration: const InputDecoration(
                labelText: '团队空间名称',
                counterText: '',
              ),
            ),
            Text(
              '创建后你将成为该空间的所有者，可继续添加成员与共享项目。',
              style: TextStyle(
                fontSize: 12,
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
            if (_error != null) ...[
              const SizedBox(height: 8),
              Text(
                _error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('workspace_create_submit'),
          onPressed: _busy ? null : _submit,
          child: const Text('创建'),
        ),
      ],
    );
  }
}

// ---- 室外地图编辑器：绘制类型选择 + 对象命名 ----

String _mapKindDefaultCode(String kind) {
  switch (kind) {
    case 'line':
      return 'road_line';
    case 'point':
      return 'poi';
    default:
      return 'zone';
  }
}

String _mapKindDefaultName(String kind) {
  switch (kind) {
    case 'line':
      return '道路/线';
    case 'point':
      return '地点';
    default:
      return '区域';
  }
}

String _mapKindLabel(String kind) {
  switch (kind) {
    case 'point':
      return '点';
    case 'line':
      return '线';
    case 'polygon':
      return '面';
    default:
      return kind;
  }
}

/// 选择或快速创建用于室外绘制的对象类型。
Future<ObjectType?> showMapDrawTypeDialog(
  BuildContext context,
  String geometryKind,
) {
  return showDialog<ObjectType>(
    context: context,
    builder: (_) => _MapDrawTypeDialog(geometryKind: geometryKind),
  );
}

class _MapDrawTypeDialog extends StatefulWidget {
  const _MapDrawTypeDialog({required this.geometryKind});

  final String geometryKind;

  @override
  State<_MapDrawTypeDialog> createState() => _MapDrawTypeDialogState();
}

class _MapDrawTypeDialogState extends State<_MapDrawTypeDialog> {
  late final TextEditingController _code;
  late final TextEditingController _name;
  String? _typeId;
  bool _creating = false;
  bool _busy = false;
  String? _error;

  List<ObjectType> _matching(AppState state) {
    final kind = widget.geometryKind;
    return state.allObjectTypes
        .where(
          (type) => type.geometryKind == kind || type.geometryKind == 'any',
        )
        .toList();
  }

  @override
  void initState() {
    super.initState();
    _code = TextEditingController(text: _mapKindDefaultCode(widget.geometryKind));
    _name = TextEditingController(text: _mapKindDefaultName(widget.geometryKind));
  }

  @override
  void dispose() {
    _code.dispose();
    _name.dispose();
    super.dispose();
  }

  Future<void> _submit(AppState state) async {
    if (_creating) {
      final code = _code.text.trim();
      final name = _name.text.trim();
      if (code.isEmpty || name.isEmpty) {
        setState(() => _error = '请填写类型编码与名称');
        return;
      }
      setState(() {
        _busy = true;
        _error = null;
      });
      try {
        final created = await state.createObjectType(
          code: code,
          name: name,
          geometryKind: widget.geometryKind,
        );
        if (mounted) {
          Navigator.of(context).pop(created);
        }
      } catch (error) {
        if (mounted) {
          setState(() {
            _busy = false;
            _error = friendlyError(error);
          });
        }
      }
      return;
    }
    final typeId = _typeId;
    if (typeId == null) {
      setState(() => _error = '请选择对象类型');
      return;
    }
    for (final type in _matching(state)) {
      if (type.id == typeId) {
        Navigator.of(context).pop(type);
        return;
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = AppScope.of(context);
    final scheme = Theme.of(context).colorScheme;
    final matching = _matching(state);
    if (_typeId == null && matching.isNotEmpty && !_creating) {
      _typeId = matching.first.id;
    }
    return AlertDialog(
      title: Text('绘制${_mapKindLabel(widget.geometryKind)} · 选择对象类型'),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (!_creating && matching.isNotEmpty) ...[
                InputDecorator(
                  decoration: const InputDecoration(labelText: '对象类型'),
                  child: DropdownButtonHideUnderline(
                    child: DropdownButton<String>(
                      key: const Key('map_draw_type_dropdown'),
                      value: _typeId,
                      isExpanded: true,
                      items: matching
                          .map(
                            (type) => DropdownMenuItem<String>(
                              value: type.id,
                              child: Text(
                                '${type.name}（${_mapKindLabel(type.geometryKind)}）',
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                          )
                          .toList(),
                      onChanged: (value) => setState(() => _typeId = value),
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    key: const Key('map_draw_type_new_button'),
                    onPressed: _busy
                        ? null
                        : () => setState(() {
                            _creating = true;
                            _code.text = _mapKindDefaultCode(widget.geometryKind);
                            _name.text = _mapKindDefaultName(widget.geometryKind);
                          }),
                    icon: const Icon(Icons.add, size: 16),
                    label: const Text('新建类型'),
                  ),
                ),
              ] else ...[
                Text(
                  '还没有可用的「${_mapKindLabel(widget.geometryKind)}」类型，将先创建一个对象类型。',
                  style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        key: const Key('map_draw_type_code'),
                        controller: _code,
                        decoration: const InputDecoration(
                          labelText: '类型编码',
                          helperText: '字母开头，如 zone / road',
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: TextField(
                        key: const Key('map_draw_type_name'),
                        controller: _name,
                        decoration: const InputDecoration(labelText: '类型名称'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Text(
                  '几何类型：${_mapKindLabel(widget.geometryKind)}',
                  style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                ),
              ],
              if (_error != null) ...[
                const SizedBox(height: 8),
                Text(_error!, style: TextStyle(color: scheme.error, fontSize: 12)),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          key: const Key('map_draw_type_cancel'),
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('map_draw_type_submit'),
          onPressed: _busy ? null : () => _submit(state),
          child: const Text('确定'),
        ),
      ],
    );
  }
}

/// 命名已绘制对象（名称 + 可选描述）。
Future<({String name, String description})?> showOutdoorObjectDialog(
  BuildContext context, {
  required String typeName,
  String? initialName,
}) {
  return showDialog<({String name, String description})>(
    context: context,
    builder: (_) => _OutdoorObjectDialog(
      typeName: typeName,
      initialName: initialName,
    ),
  );
}

class _OutdoorObjectDialog extends StatefulWidget {
  const _OutdoorObjectDialog({
    required this.typeName,
    this.initialName,
  });

  final String typeName;
  final String? initialName;

  @override
  State<_OutdoorObjectDialog> createState() => _OutdoorObjectDialogState();
}

class _OutdoorObjectDialogState extends State<_OutdoorObjectDialog> {
  late final TextEditingController _name;
  late final TextEditingController _description;
  String? _error;

  @override
  void initState() {
    super.initState();
    _name = TextEditingController(text: widget.initialName ?? '');
    _description = TextEditingController();
  }

  @override
  void dispose() {
    _name.dispose();
    _description.dispose();
    super.dispose();
  }

  void _submit() {
    final name = _name.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入对象名称');
      return;
    }
    Navigator.of(context).pop(
      (name: name, description: _description.text.trim()),
    );
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return AlertDialog(
      title: const Text('保存地图对象'),
      content: SizedBox(
        width: 420,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(
              '对象类型：${widget.typeName}',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('outdoor_object_name_field'),
              controller: _name,
              autofocus: true,
              maxLength: 128,
              decoration: const InputDecoration(
                labelText: '名称',
                counterText: '',
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('outdoor_object_desc_field'),
              controller: _description,
              maxLines: 3,
              decoration: const InputDecoration(labelText: '描述（可选）'),
            ),
            if (_error != null) ...[
              const SizedBox(height: 8),
              Text(_error!, style: TextStyle(color: scheme.error, fontSize: 12)),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          key: const Key('outdoor_object_cancel'),
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('outdoor_object_submit'),
          onPressed: _submit,
          child: const Text('保存'),
        ),
      ],
    );
  }
}
