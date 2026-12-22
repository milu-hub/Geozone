import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/file_picker.dart';
import 'package:geozone_frontend/core/local_projection.dart';
import 'package:geozone_frontend/models/indoor.dart';
import 'package:geozone_frontend/models/json_utils.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/object_type.dart';
import 'package:geozone_frontend/state/indoor_editor_state.dart';

Future<void> showBuildingDialog(
  BuildContext context,
  IndoorEditorState editor,
) {
  return showDialog<void>(
    context: context,
    builder: (_) => _BuildingDialog(editor: editor),
  );
}

class _BuildingDialog extends StatefulWidget {
  const _BuildingDialog({required this.editor});
  final IndoorEditorState editor;

  @override
  State<_BuildingDialog> createState() => _BuildingDialogState();
}

class _BuildingDialogState extends State<_BuildingDialog> {
  final _name = TextEditingController();
  final _type = TextEditingController();
  final _address = TextEditingController();
  final _description = TextEditingController();
  final _lat = TextEditingController();
  final _lng = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _name.dispose();
    _type.dispose();
    _address.dispose();
    _description.dispose();
    _lat.dispose();
    _lng.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _name.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入建筑名称');
      return;
    }
    final latText = _lat.text.trim();
    final lngText = _lng.text.trim();
    double? lat;
    double? lng;
    if (latText.isNotEmpty || lngText.isNotEmpty) {
      lat = double.tryParse(latText);
      lng = double.tryParse(lngText);
      if (lat == null ||
          lng == null ||
          lat < -90 ||
          lat > 90 ||
          lng < -180 ||
          lng > 180) {
        setState(() => _error = '请输入合法的经纬度（纬度 -90~90，经度 -180~180），或两者都留空');
        return;
      }
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.editor.createBuilding(
        name: name,
        buildingType: _type.text,
        address: _address.text,
        description: _description.text,
        lat: lat,
        lng: lng,
      );
      if (mounted) {
        Navigator.of(context).pop();
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = friendlyError(error);
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return AlertDialog(
      title: const Text('新建建筑'),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                key: const Key('building_name_field'),
                controller: _name,
                autofocus: true,
                maxLength: 128,
                decoration: const InputDecoration(
                  labelText: '建筑名称',
                  counterText: '',
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const Key('building_type_field'),
                controller: _type,
                decoration: const InputDecoration(
                  labelText: '建筑类型（可选，如 residential / office / school）',
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _address,
                decoration: const InputDecoration(labelText: '地址（可选）'),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: _description,
                maxLines: 2,
                decoration: const InputDecoration(labelText: '描述（可选）'),
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      key: const Key('building_lat_field'),
                      controller: _lat,
                      keyboardType: const TextInputType.numberWithOptions(
                        signed: true,
                        decimal: true,
                      ),
                      decoration: const InputDecoration(labelText: '纬度 lat（可选）'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: TextField(
                      key: const Key('building_lng_field'),
                      controller: _lng,
                      keyboardType: const TextInputType.numberWithOptions(
                        signed: true,
                        decimal: true,
                      ),
                      decoration: const InputDecoration(labelText: '经度 lng（可选）'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                '经纬度用于在地图页定位建筑；留空时建筑暂以占位几何创建，不影响室内编辑。',
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
              ),
              if (_error != null) ...[
                const SizedBox(height: 8),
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
          key: const Key('building_create_submit'),
          onPressed: _busy ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : const Text('创建并进入'),
        ),
      ],
    );
  }
}

Future<void> showFloorDialog(
  BuildContext context,
  IndoorEditorState editor, {
  FloorInfo? floor,
}) {
  return showDialog<void>(
    context: context,
    builder: (_) => _FloorDialog(editor: editor, floor: floor),
  );
}

class _FloorDialog extends StatefulWidget {
  const _FloorDialog({required this.editor, this.floor});
  final IndoorEditorState editor;
  final FloorInfo? floor;

  @override
  State<_FloorDialog> createState() => _FloorDialogState();
}

class _FloorDialogState extends State<_FloorDialog> {
  late final TextEditingController _name;
  late final TextEditingController _level;
  late final TextEditingController _width;
  late final TextEditingController _height;
  late final TextEditingController _heightM;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final floor = widget.floor;
    _name = TextEditingController(text: floor?.name ?? '');
    _level = TextEditingController(text: floor?.levelIndex.toString() ?? '1');
    _width = TextEditingController(
      text: floor?.planeWidthM?.toString() ?? '40',
    );
    _height = TextEditingController(
      text: floor?.planeHeightM?.toString() ?? '30',
    );
    _heightM = TextEditingController(text: floor?.heightM?.toString() ?? '');
  }

  @override
  void dispose() {
    _name.dispose();
    _level.dispose();
    _width.dispose();
    _height.dispose();
    _heightM.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _name.text.trim();
    final level = int.tryParse(_level.text.trim());
    if (name.isEmpty) {
      setState(() => _error = '请输入楼层名称');
      return;
    }
    if (level == null || level < -100 || level > 1000) {
      setState(() => _error = '楼层序号须为 -100~1000 的整数（如 -1 表示地下一层）');
      return;
    }
    final widthText = _width.text.trim();
    final heightText = _height.text.trim();
    double? width;
    double? height;
    if (widthText.isNotEmpty || heightText.isNotEmpty) {
      width = double.tryParse(widthText);
      height = double.tryParse(heightText);
      if (width == null || height == null || width <= 0 || height <= 0) {
        setState(() => _error = '平面尺寸须为正数（米）；宽高同时填写或同时留空');
        return;
      }
    }
    final heightMText = _heightM.text.trim();
    double? heightM;
    if (heightMText.isNotEmpty) {
      heightM = double.tryParse(heightMText);
      if (heightM == null || heightM <= 0) {
        setState(() => _error = '层高须为正数（米）');
        return;
      }
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final floor = widget.floor;
      if (floor == null) {
        await widget.editor.createFloor(
          name: name,
          levelIndex: level,
          planeWidthM: width,
          planeHeightM: height,
          heightM: heightM,
        );
      } else {
        await widget.editor.updateFloor(
          floor,
          name: name,
          levelIndex: level,
          planeWidthM: width,
          planeHeightM: height,
          heightM: heightM,
        );
      }
      if (mounted) {
        Navigator.of(context).pop();
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = friendlyError(error);
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return AlertDialog(
      title: Text(widget.floor == null ? '新建楼层' : '编辑楼层'),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                key: const Key('floor_name_field'),
                controller: _name,
                autofocus: true,
                maxLength: 32,
                decoration: const InputDecoration(
                  labelText: '楼层名称（如 B1 / 1F / 2F）',
                  counterText: '',
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const Key('floor_level_field'),
                controller: _level,
                keyboardType: const TextInputType.numberWithOptions(signed: true),
                decoration: const InputDecoration(
                  labelText: '楼层序号 level_index',
                  helperText: '同建筑内唯一；-1 地下一层、0 一层、1 二层…',
                ),
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      key: const Key('floor_width_field'),
                      controller: _width,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(labelText: '平面宽（米）'),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: TextField(
                      key: const Key('floor_height_field'),
                      controller: _height,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(labelText: '平面高（米）'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              TextField(
                key: const Key('floor_height_m_field'),
                controller: _heightM,
                keyboardType: const TextInputType.numberWithOptions(decimal: true),
                decoration: const InputDecoration(labelText: '层高（米，可选）'),
              ),
              if (_error != null) ...[
                const SizedBox(height: 8),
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
          key: const Key('floor_submit'),
          onPressed: _busy ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(widget.floor == null ? '创建' : '保存'),
        ),
      ],
    );
  }
}

/// 锚定校准；返回重算对象数量（null 表示取消）。
Future<int?> showAnchorDialog(
  BuildContext context,
  IndoorEditorState editor,
  FloorInfo floor,
) {
  return showDialog<int>(
    context: context,
    builder: (_) => _AnchorDialog(editor: editor, floor: floor),
  );
}

class _AnchorRow {
  _AnchorRow({
    required String lx,
    required String ly,
    required String lng,
    required String lat,
  }) : lx = TextEditingController(text: lx),
       ly = TextEditingController(text: ly),
       lng = TextEditingController(text: lng),
       lat = TextEditingController(text: lat);

  final TextEditingController lx;
  final TextEditingController ly;
  final TextEditingController lng;
  final TextEditingController lat;

  void dispose() {
    lx.dispose();
    ly.dispose();
    lng.dispose();
    lat.dispose();
  }
}

class _AnchorDialog extends StatefulWidget {
  const _AnchorDialog({required this.editor, required this.floor});
  final IndoorEditorState editor;
  final FloorInfo floor;

  @override
  State<_AnchorDialog> createState() => _AnchorDialogState();
}

const List<String> _affineKeys = ['a', 'b', 'c', 'd', 'e', 'f'];

class _AnchorDialogState extends State<_AnchorDialog> {
  final _affineControllers = List<TextEditingController>.generate(
    6,
    (_) => TextEditingController(),
  );
  final List<_AnchorRow> _rows = <_AnchorRow>[];
  bool _useAffine = false;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final anchor = widget.floor.anchor;
    final a = asDoubleOrNull(anchor['a']) ?? 1.0;
    final b = asDoubleOrNull(anchor['b']) ?? 0.0;
    final c = asDoubleOrNull(anchor['c']) ?? 0.0;
    final d = asDoubleOrNull(anchor['d']) ?? 0.0;
    final e = asDoubleOrNull(anchor['e']) ?? 1.0;
    final f = asDoubleOrNull(anchor['f']) ?? 0.0;
    final values = [a, b, c, d, e, f];
    for (var i = 0; i < 6; i++) {
      _affineControllers[i].text = values[i].toString();
    }
    _rows.add(
      _AnchorRow(
        lx: '0',
        ly: '0',
        lng: c.toStringAsFixed(6),
        lat: f.toStringAsFixed(6),
      ),
    );
    _rows.add(
      _AnchorRow(
        lx: '10',
        ly: '0',
        lng: (a * 10 + c).toStringAsFixed(6),
        lat: (d * 10 + f).toStringAsFixed(6),
      ),
    );
  }

  @override
  void dispose() {
    for (final controller in _affineControllers) {
      controller.dispose();
    }
    for (final row in _rows) {
      row.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    List<Map<String, dynamic>>? controlPoints;
    Map<String, dynamic>? affine;
    if (_useAffine) {
      final values = <double>[];
      for (final controller in _affineControllers) {
        final parsed = double.tryParse(controller.text.trim());
        if (parsed == null) {
          setState(() => _error = '仿射参数 a~f 必须全部为数字');
          return;
        }
        values.add(parsed);
      }
      affine = <String, dynamic>{
        'a': values[0],
        'b': values[1],
        'c': values[2],
        'd': values[3],
        'e': values[4],
        'f': values[5],
      };
    } else {
      if (_rows.length < 2) {
        setState(() => _error = '至少需要 2 组控制点');
        return;
      }
      controlPoints = <Map<String, dynamic>>[];
      for (var i = 0; i < _rows.length; i++) {
        final row = _rows[i];
        final lx = double.tryParse(row.lx.text.trim());
        final ly = double.tryParse(row.ly.text.trim());
        final lng = double.tryParse(row.lng.text.trim());
        final lat = double.tryParse(row.lat.text.trim());
        if (lx == null ||
            ly == null ||
            lng == null ||
            lat == null ||
            lng < -180 ||
            lng > 180 ||
            lat < -90 ||
            lat > 90) {
          setState(() => _error = '第 ${i + 1} 组控制点数值不合法（本地 x/y 为米，经纬度范围内）');
          return;
        }
        controlPoints.add(<String, dynamic>{
          'local': <String, dynamic>{'x': lx, 'y': ly},
          'global': <String, dynamic>{'lat': lat, 'lng': lng},
        });
      }
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await widget.editor.setFloorAnchor(
        widget.floor,
        controlPoints: controlPoints,
        affine: affine,
      );
      final updated = asInt(result['updated']);
      if (mounted) {
        Navigator.of(context).pop(updated);
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = friendlyError(error);
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return ListenableBuilder(
      listenable: widget.editor,
      builder: (context, _) {
        final taskStatus = widget.editor.anchorTaskStatus;
        return AlertDialog(
          title: Text('楼层锚定 · ${widget.floor.name}'),
          content: SizedBox(
            width: 520,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    '锚定将楼层本地米制坐标 (x 向东, y 向北) 仿射映射到 WGS84：'
                    'lng = a*x + b*y + c，lat = d*x + e*y + f。提交后服务端异步重算该层对象派生几何。',
                    style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                  ),
                  const SizedBox(height: 10),
                  SegmentedButton<bool>(
                    segments: const [
                      ButtonSegment(value: false, label: Text('控制点对')),
                      ButtonSegment(value: true, label: Text('仿射参数')),
                    ],
                    selected: {_useAffine},
                    onSelectionChanged: _busy
                        ? null
                        : (selection) => setState(() {
                            _useAffine = selection.first;
                            _error = null;
                          }),
                  ),
                  const SizedBox(height: 12),
                  if (_useAffine) ..._buildAffineFields() else ..._buildControlPointFields(),
                  if (taskStatus != null) ...[
                    const SizedBox(height: 10),
                    LinearProgressIndicator(minHeight: 3),
                    const SizedBox(height: 4),
                    Text(
                      '锚定重算任务状态：$taskStatus…',
                      style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                    ),
                  ],
                  if (_error != null) ...[
                    const SizedBox(height: 8),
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
              key: const Key('anchor_submit'),
              onPressed: _busy ? null : _submit,
              child: _busy
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Text('提交并重算'),
            ),
          ],
        );
      },
    );
  }

  List<Widget> _buildControlPointFields() {
    const labels = ['a', 'b', 'c', 'd', 'e', 'f'];
    final children = <Widget>[
      for (var i = 0; i < _rows.length; i++) ...[
        Row(
          children: [
            SizedBox(
              width: 38,
              child: Text('点${i + 1}', style: const TextStyle(fontSize: 12)),
            ),
            Expanded(
              child: TextField(
                key: Key('anchor_lx_$i'),
                controller: _rows[i].lx,
                keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                decoration: const InputDecoration(labelText: '本地 x(m)', isDense: true),
              ),
            ),
            const SizedBox(width: 6),
            Expanded(
              child: TextField(
                key: Key('anchor_ly_$i'),
                controller: _rows[i].ly,
                keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                decoration: const InputDecoration(labelText: '本地 y(m)', isDense: true),
              ),
            ),
            const SizedBox(width: 6),
            Expanded(
              child: TextField(
                key: Key('anchor_lng_$i'),
                controller: _rows[i].lng,
                keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                decoration: const InputDecoration(labelText: '经度 lng', isDense: true),
              ),
            ),
            const SizedBox(width: 6),
            Expanded(
              child: TextField(
                key: Key('anchor_lat_$i'),
                controller: _rows[i].lat,
                keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                decoration: const InputDecoration(labelText: '纬度 lat', isDense: true),
              ),
            ),
            IconButton(
              tooltip: '删除控制点',
              visualDensity: VisualDensity.compact,
              onPressed: _busy || _rows.length <= 2
                  ? null
                  : () {
                      final removed = _rows.removeAt(i);
                      removed.dispose();
                      setState(() {});
                    },
              icon: const Icon(Icons.remove_circle_outline, size: 18),
            ),
          ],
        ),
        const SizedBox(height: 8),
      ],
      Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(
          key: const Key('anchor_add_point'),
          onPressed: _busy
              ? null
              : () {
                  setState(() {
                    _rows.add(_AnchorRow(lx: '', ly: '', lng: '', lat: ''));
                  });
                },
          icon: const Icon(Icons.add, size: 18),
          label: const Text('添加控制点'),
        ),
      ),
      Text(
        '至少 2 组控制点，且控制点不能共线；参数 a~f 见 ${labels.join('/')}。',
        style: TextStyle(fontSize: 11, color: Theme.of(context).colorScheme.onSurfaceVariant),
      ),
    ];
    return children;
  }

  List<Widget> _buildAffineFields() {
    const labels = ['a（x→lng）', 'b（y→lng）', 'c（lng 偏移）', 'd（x→lat）', 'e（y→lat）', 'f（lat 偏移）'];
    return [
      Row(
        children: [
          for (var i = 0; i < 3; i++) ...[
            Expanded(
              child: TextField(
                key: Key('anchor_${_affineKeys[i]}'),
                controller: _affineControllers[i],
                keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                decoration: InputDecoration(labelText: labels[i], isDense: true),
              ),
            ),
            if (i != 2) const SizedBox(width: 8),
          ],
        ],
      ),
      const SizedBox(height: 10),
      Row(
        children: [
          for (var i = 3; i < 6; i++) ...[
            Expanded(
              child: TextField(
                key: Key('anchor_${_affineKeys[i]}'),
                controller: _affineControllers[i],
                keyboardType: const TextInputType.numberWithOptions(decimal: true, signed: true),
                decoration: InputDecoration(labelText: labels[i], isDense: true),
              ),
            ),
            if (i != 5) const SizedBox(width: 8),
          ],
        ],
      ),
    ];
  }
}

/// 新建/编辑空间；返回创建或更新后的对象（取消返回 null）。
Future<MapObject?> showSpaceDialog(
  BuildContext context,
  IndoorEditorState editor, {
  List<LocalPoint>? ring,
  MapObject? space,
  String? initialName,
}) {
  return showDialog<MapObject>(
    context: context,
    builder: (_) => _SpaceDialog(
      editor: editor,
      ring: ring,
      space: space,
      initialName: initialName,
    ),
  );
}

class _SpaceDialog extends StatefulWidget {
  const _SpaceDialog({
    required this.editor,
    this.ring,
    this.space,
    this.initialName,
  });
  final IndoorEditorState editor;
  final List<LocalPoint>? ring;
  final MapObject? space;
  final String? initialName;

  @override
  State<_SpaceDialog> createState() => _SpaceDialogState();
}

class _SpaceDialogState extends State<_SpaceDialog> {
  late final TextEditingController _name;
  late final TextEditingController _spaceType;
  bool _busy = false;
  String? _error;

  static const _suggestions = ['room', 'corridor', 'shop', 'public_area', 'office', 'storage'];

  @override
  void initState() {
    super.initState();
    _name = TextEditingController(
      text: widget.space?.name ?? widget.initialName ?? '',
    );
    _spaceType = TextEditingController(
      text: (widget.space == null ? null : spaceTypeOf(widget.space!)) ?? 'room',
    );
  }

  @override
  void dispose() {
    _name.dispose();
    _spaceType.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _name.text.trim();
    final spaceType = _spaceType.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入空间名称');
      return;
    }
    if (spaceType.isEmpty || spaceType.length > 16) {
      setState(() => _error = '空间类型须为 1~16 个字符（如 room / corridor / shop）');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final space = widget.space;
      final MapObject result;
      if (space == null) {
        result = await widget.editor.createSpace(
          name: name,
          spaceType: spaceType,
          ring: widget.ring!,
        );
      } else {
        result = await widget.editor.updateSpace(
          space,
          name: name,
          spaceType: spaceType,
        );
      }
      if (mounted) {
        Navigator.of(context).pop(result);
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = friendlyError(error);
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return AlertDialog(
      title: Text(widget.space == null ? '新建空间' : '编辑空间'),
      content: SizedBox(
        width: 440,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              TextField(
                key: const Key('space_name_field'),
                controller: _name,
                autofocus: true,
                maxLength: 128,
                decoration: const InputDecoration(
                  labelText: '空间名称',
                  counterText: '',
                ),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const Key('space_type_field'),
                controller: _spaceType,
                maxLength: 16,
                decoration: const InputDecoration(
                  labelText: '空间类型 space_type',
                  helperText: '建议值 room/corridor/shop/public_area，可扩展',
                ),
              ),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  for (final value in _suggestions)
                    ActionChip(
                      label: Text('${spaceTypeLabel(value)}（$value）'),
                      onPressed: _busy
                          ? null
                          : () => setState(() => _spaceType.text = value),
                    ),
                ],
              ),
              if (_error != null) ...[
                const SizedBox(height: 8),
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
          key: const Key('space_submit'),
          onPressed: _busy ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(widget.space == null ? '创建' : '保存'),
        ),
      ],
    );
  }
}

/// 新建/编辑门；返回创建或更新后的对象（取消返回 null）。
Future<MapObject?> showDoorDialog(
  BuildContext context,
  IndoorEditorState editor, {
  LocalPoint? point,
  MapObject? door,
}) {
  return showDialog<MapObject>(
    context: context,
    builder: (_) => _DoorDialog(editor: editor, point: point, door: door),
  );
}

class _DoorDialog extends StatefulWidget {
  const _DoorDialog({required this.editor, this.point, this.door});
  final IndoorEditorState editor;
  final LocalPoint? point;
  final MapObject? door;

  @override
  State<_DoorDialog> createState() => _DoorDialogState();
}

class _DoorDialogState extends State<_DoorDialog> {
  late final TextEditingController _name;
  late String _spaceAId;
  late String _spaceBId;
  late bool _isEntrance;
  late String _openingStatus;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final door = widget.door;
    _name = TextEditingController(text: door?.name ?? '');
    _spaceAId = (door == null ? null : doorSpaceAIdOf(door)) ?? '';
    _spaceBId = (door == null ? null : doorSpaceBIdOf(door)) ?? '';
    _isEntrance = door == null ? false : doorIsEntranceOf(door);
    _openingStatus = (door == null ? null : doorOpeningStatusOf(door)) ?? 'unknown';
  }

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _name.text.trim();
    if (_spaceAId.isNotEmpty &&
        _spaceBId.isNotEmpty &&
        _spaceAId == _spaceBId) {
      setState(() => _error = '门的两端空间不能相同');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final door = widget.door;
      final MapObject result;
      if (door == null) {
        result = await widget.editor.createDoor(
          name: name.isEmpty ? null : name,
          point: widget.point!,
          spaceAId: _spaceAId.isEmpty ? null : _spaceAId,
          spaceBId: _spaceBId.isEmpty ? null : _spaceBId,
          isEntrance: _isEntrance,
          openingStatus: _openingStatus,
        );
      } else {
        result = await widget.editor.updateDoor(
          door,
          name: name.isEmpty ? null : name,
          point: widget.point,
          spaceAId: _spaceAId.isEmpty ? null : _spaceAId,
          spaceBId: _spaceBId.isEmpty ? null : _spaceBId,
          isEntrance: _isEntrance,
          openingStatus: _openingStatus,
        );
      }
      if (mounted) {
        Navigator.of(context).pop(result);
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = friendlyError(error);
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final spaces = widget.editor.spaces;
    return AlertDialog(
      title: Text(widget.door == null ? '放置门' : '编辑门'),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (widget.point != null)
                Text(
                  '落点：(${widget.point!.x.toStringAsFixed(2)}, ${widget.point!.y.toStringAsFixed(2)}) m（楼层本地坐标）',
                  style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                ),
              const SizedBox(height: 10),
              TextField(
                key: const Key('door_name_field'),
                controller: _name,
                maxLength: 128,
                decoration: const InputDecoration(
                  labelText: '名称（可选，默认按入口/门自动命名）',
                  counterText: '',
                ),
              ),
              const SizedBox(height: 10),
              InputDecorator(
                decoration: const InputDecoration(labelText: '开启状态', isDense: true),
                child: DropdownButtonHideUnderline(
                  child: DropdownButton<String>(
                    key: const Key('door_status_dropdown'),
                    value: const ['unknown', 'open', 'restricted', 'closed'].contains(_openingStatus)
                        ? _openingStatus
                        : 'unknown',
                    isExpanded: true,
                    isDense: true,
                    items: const [
                      DropdownMenuItem(value: 'unknown', child: Text('未知')),
                      DropdownMenuItem(value: 'open', child: Text('开启')),
                      DropdownMenuItem(value: 'restricted', child: Text('受限')),
                      DropdownMenuItem(value: 'closed', child: Text('关闭')),
                    ],
                    onChanged: _busy
                        ? null
                        : (value) => setState(() => _openingStatus = value ?? 'unknown'),
                  ),
                ),
              ),
              const SizedBox(height: 10),
              InputDecorator(
                decoration: const InputDecoration(labelText: '空间 A（可选）', isDense: true),
                child: DropdownButtonHideUnderline(
                  child: DropdownButton<String>(
                    key: const Key('door_space_a_dropdown'),
                    value: spaces.any((space) => space.id == _spaceAId) ? _spaceAId : '',
                    isExpanded: true,
                    isDense: true,
                    items: [
                      const DropdownMenuItem(value: '', child: Text('无（通向室外/电梯厅）')),
                      for (final space in spaces)
                        DropdownMenuItem(
                          value: space.id,
                          child: Text(space.name, overflow: TextOverflow.ellipsis),
                        ),
                    ],
                    onChanged: _busy
                        ? null
                        : (value) => setState(() => _spaceAId = value ?? ''),
                  ),
                ),
              ),
              const SizedBox(height: 10),
              InputDecorator(
                decoration: const InputDecoration(labelText: '空间 B（可选）', isDense: true),
                child: DropdownButtonHideUnderline(
                  child: DropdownButton<String>(
                    key: const Key('door_space_b_dropdown'),
                    value: spaces.any((space) => space.id == _spaceBId) ? _spaceBId : '',
                    isExpanded: true,
                    isDense: true,
                    items: [
                      const DropdownMenuItem(value: '', child: Text('无（通向室外/电梯厅）')),
                      for (final space in spaces)
                        DropdownMenuItem(
                          value: space.id,
                          child: Text(space.name, overflow: TextOverflow.ellipsis),
                        ),
                    ],
                    onChanged: _busy
                        ? null
                        : (value) => setState(() => _spaceBId = value ?? ''),
                  ),
                ),
              ),
              SwitchListTile(
                key: const Key('door_entrance_switch'),
                contentPadding: EdgeInsets.zero,
                title: const Text('作为建筑入口（is_entrance）'),
                subtitle: const Text('入口门可经楼层锚定投影到室外，用于室内外衔接'),
                value: _isEntrance,
                onChanged: _busy
                    ? null
                    : (value) => setState(() => _isEntrance = value),
              ),
              if (_error != null) ...[
                const SizedBox(height: 6),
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
          key: const Key('door_submit'),
          onPressed: _busy || widget.point == null && widget.door == null ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(widget.door == null ? '放置' : '保存'),
        ),
      ],
    );
  }
}

/// 新建同层连接；返回创建结果（取消返回 null）。
Future<ConnectionInfo?> showConnectionDialog(
  BuildContext context,
  IndoorEditorState editor, {
  required MapObject spaceA,
  required MapObject spaceB,
}) {
  return showDialog<ConnectionInfo>(
    context: context,
    builder: (_) => _ConnectionDialog(
      editor: editor,
      spaceA: spaceA,
      spaceB: spaceB,
    ),
  );
}

class _ConnectionDialog extends StatefulWidget {
  const _ConnectionDialog({
    required this.editor,
    required this.spaceA,
    required this.spaceB,
  });
  final IndoorEditorState editor;
  final MapObject spaceA;
  final MapObject spaceB;

  @override
  State<_ConnectionDialog> createState() => _ConnectionDialogState();
}

class _ConnectionDialogState extends State<_ConnectionDialog> {
  String _connectionType = 'walkable';
  bool _isOpen = true;
  bool _busy = false;
  String? _error;

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final created = await widget.editor.createConnection(
        spaceAId: widget.spaceA.id,
        spaceBId: widget.spaceB.id,
        connectionType: _connectionType,
        isOpen: _isOpen,
      );
      if (mounted) {
        Navigator.of(context).pop(created);
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = friendlyError(error);
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return AlertDialog(
      title: const Text('新建同层连接'),
      content: SizedBox(
        width: 400,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text('${widget.spaceA.name} ↔ ${widget.spaceB.name}'),
            const SizedBox(height: 4),
            Text(
              '同层连接用于同楼层空间之间的直接通行；跨层请使用连接器。',
              style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
            ),
            const SizedBox(height: 12),
            InputDecorator(
              decoration: const InputDecoration(labelText: '连接类型', isDense: true),
              child: DropdownButtonHideUnderline(
                child: DropdownButton<String>(
                  key: const Key('connection_type_dropdown'),
                  value: _connectionType,
                  isExpanded: true,
                  isDense: true,
                  items: const [
                    DropdownMenuItem(value: 'walkable', child: Text('可通行（walkable）')),
                    DropdownMenuItem(value: 'passage', child: Text('通道（passage）')),
                  ],
                  onChanged: _busy
                      ? null
                      : (value) => setState(() => _connectionType = value ?? 'walkable'),
                ),
              ),
            ),
            SwitchListTile(
              key: const Key('connection_open_switch'),
              contentPadding: EdgeInsets.zero,
              title: const Text('当前开放通行'),
              value: _isOpen,
              onChanged: _busy ? null : (value) => setState(() => _isOpen = value),
            ),
            if (_error != null) Text(_error!, style: TextStyle(color: scheme.error)),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('connection_submit'),
          onPressed: _busy ? null : _submit,
          child: const Text('创建连接'),
        ),
      ],
    );
  }
}

/// 新建/编辑跨层连接器；返回创建或更新结果（取消返回 null）。
Future<ConnectorInfo?> showConnectorDialog(
  BuildContext context,
  IndoorEditorState editor, {
  ConnectorInfo? connector,
}) {
  return showDialog<ConnectorInfo>(
    context: context,
    builder: (_) => _ConnectorDialog(editor: editor, connector: connector),
  );
}

class _ConnectorDialog extends StatefulWidget {
  const _ConnectorDialog({required this.editor, this.connector});
  final IndoorEditorState editor;
  final ConnectorInfo? connector;

  @override
  State<_ConnectorDialog> createState() => _ConnectorDialogState();
}

class _ConnectorDialogState extends State<_ConnectorDialog> {
  late final TextEditingController _name;
  late final TextEditingController _accessRestriction;
  final Map<int, TextEditingController> _xControllers = {};
  final Map<int, TextEditingController> _yControllers = {};
  final Set<int> _selectedLevels = <int>{};
  String _connectorType = 'elevator';
  String _verifiedStatus = 'unverified';
  bool _bidirectional = true;
  bool _isOpen = true;
  bool _accessible = false;
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final connector = widget.connector;
    _name = TextEditingController(text: connector?.name ?? '');
    _accessRestriction = TextEditingController(
      text: connector?.accessRestriction ?? '',
    );
    _connectorType = connector?.connectorType ?? 'elevator';
    _verifiedStatus = connector?.verifiedStatus ?? 'unverified';
    _bidirectional = connector?.bidirectional ?? true;
    _isOpen = connector?.isOpen ?? true;
    _accessible = connector?.accessible ?? false;

    final floors = widget.editor.floors;
    for (final floor in floors) {
      final existing = connector?.positionAtLevel(floor.levelIndex);
      final defaultX = existing?.x ?? (floor.planeWidthM ?? 10) / 2;
      final defaultY = existing?.y ?? (floor.planeHeightM ?? 10) / 2;
      _xControllers[floor.levelIndex] = TextEditingController(
        text: _trimNumber(defaultX),
      );
      _yControllers[floor.levelIndex] = TextEditingController(
        text: _trimNumber(defaultY),
      );
    }
    if (connector != null) {
      _selectedLevels.addAll(connector.floorIds);
    }
    // 默认选中楼层序号最接近 1 的前两层（若不存在则取前两层）
    if (_selectedLevels.isEmpty && floors.length >= 2) {
      final ordered = List<FloorInfo>.of(floors)
        ..sort((a, b) => (a.levelIndex - 1).abs().compareTo((b.levelIndex - 1).abs()));
      _selectedLevels.add(ordered[0].levelIndex);
      _selectedLevels.add(ordered[1].levelIndex);
    }
  }

  String _trimNumber(double value) {
    if (value == value.roundToDouble()) {
      return value.toInt().toString();
    }
    return value.toString();
  }

  @override
  void dispose() {
    _name.dispose();
    _accessRestriction.dispose();
    for (final controller in _xControllers.values) {
      controller.dispose();
    }
    for (final controller in _yControllers.values) {
      controller.dispose();
    }
    super.dispose();
  }

  Future<void> _submit() async {
    final floors = widget.editor.floors;
    if (_selectedLevels.length < 2) {
      setState(() => _error = '跨层连接器至少需要连接 2 个楼层');
      return;
    }
    final positions = <ConnectorPosition>[];
    for (final floor in floors) {
      if (!_selectedLevels.contains(floor.levelIndex)) {
        continue;
      }
      final x = double.tryParse(
        _xControllers[floor.levelIndex]?.text.trim() ?? '',
      );
      final y = double.tryParse(
        _yControllers[floor.levelIndex]?.text.trim() ?? '',
      );
      if (x == null || y == null) {
        setState(() => _error = '楼层 ${floor.name} 的落点 x/y 必须为数字');
        return;
      }
      positions.add(
        ConnectorPosition(levelIndex: floor.levelIndex, x: x, y: y),
      );
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final ConnectorInfo result;
      final connector = widget.connector;
      if (connector == null) {
        result = await widget.editor.createConnector(
          name: _name.text.trim().isEmpty ? null : _name.text.trim(),
          connectorType: _connectorType,
          positions: positions,
          bidirectional: _bidirectional,
          isOpen: _isOpen,
          accessible: _accessible,
          verifiedStatus: _verifiedStatus,
          accessRestriction: _accessRestriction.text,
        );
      } else {
        result = await widget.editor.updateConnector(
          connector,
          name: _name.text.trim().isEmpty ? null : _name.text.trim(),
          connectorType: _connectorType,
          positions: positions,
          bidirectional: _bidirectional,
          isOpen: _isOpen,
          accessible: _accessible,
          verifiedStatus: _verifiedStatus,
          accessRestriction: _accessRestriction.text,
        );
      }
      if (mounted) {
        Navigator.of(context).pop(result);
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _error = friendlyError(error);
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final floors = List<FloorInfo>.of(widget.editor.floors)
      ..sort((a, b) => a.levelIndex.compareTo(b.levelIndex));
    return AlertDialog(
      title: Text(widget.connector == null ? '新建跨层连接器' : '编辑跨层连接器'),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    flex: 2,
                    child: TextField(
                      key: const Key('connector_name_field'),
                      controller: _name,
                      maxLength: 128,
                      decoration: const InputDecoration(
                        labelText: '名称（可选，默认按类型自动命名）',
                        counterText: '',
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: InputDecorator(
                      decoration: const InputDecoration(labelText: '类型', isDense: true),
                      child: DropdownButtonHideUnderline(
                        child: DropdownButton<String>(
                          key: const Key('connector_type_dropdown'),
                          value: _connectorType,
                          isExpanded: true,
                          isDense: true,
                          items: const [
                            DropdownMenuItem(value: 'elevator', child: Text('电梯')),
                            DropdownMenuItem(value: 'stairs', child: Text('楼梯')),
                            DropdownMenuItem(value: 'escalator', child: Text('扶梯')),
                            DropdownMenuItem(value: 'ramp', child: Text('坡道')),
                          ],
                          onChanged: _busy
                              ? null
                              : (value) => setState(() => _connectorType = value ?? 'elevator'),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                '参与楼层（至少 2 层）与各层落点（楼层本地米制坐标 x/y）：',
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 6),
              if (floors.isEmpty)
                Text('当前建筑还没有楼层，请先创建楼层', style: TextStyle(color: scheme.error))
              else
                for (final floor in floors)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 6),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        CheckboxListTile(
                          key: Key('connector_floor_${floor.levelIndex}'),
                          contentPadding: EdgeInsets.zero,
                          dense: true,
                          controlAffinity: ListTileControlAffinity.leading,
                          title: Text('${floor.name}（${floor.levelIndex} 层）'),
                          value: _selectedLevels.contains(floor.levelIndex),
                          onChanged: _busy
                              ? null
                              : (checked) {
                                  setState(() {
                                    if (checked ?? false) {
                                      _selectedLevels.add(floor.levelIndex);
                                    } else {
                                      _selectedLevels.remove(floor.levelIndex);
                                    }
                                  });
                                },
                        ),
                        if (_selectedLevels.contains(floor.levelIndex))
                          Padding(
                            padding: const EdgeInsets.only(left: 32, bottom: 4),
                            child: Row(
                              children: [
                                Expanded(
                                  child: TextField(
                                    key: Key('connector_x_${floor.levelIndex}'),
                                    controller: _xControllers[floor.levelIndex],
                                    keyboardType: const TextInputType.numberWithOptions(
                                      decimal: true,
                                      signed: true,
                                    ),
                                    decoration: const InputDecoration(
                                      labelText: 'x（米）',
                                      isDense: true,
                                    ),
                                  ),
                                ),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: TextField(
                                    key: Key('connector_y_${floor.levelIndex}'),
                                    controller: _yControllers[floor.levelIndex],
                                    keyboardType: const TextInputType.numberWithOptions(
                                      decimal: true,
                                      signed: true,
                                    ),
                                    decoration: const InputDecoration(
                                      labelText: 'y（米）',
                                      isDense: true,
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                      ],
                    ),
                  ),
              const SizedBox(height: 4),
              Wrap(
                spacing: 4,
                runSpacing: 0,
                children: [
                  _compactSwitch('connector_open_switch', '开放', _isOpen, (v) => _isOpen = v),
                  _compactSwitch('connector_bidirectional_switch', '双向', _bidirectional, (v) => _bidirectional = v),
                  _compactSwitch('connector_accessible_switch', '无障碍', _accessible, (v) => _accessible = v),
                ],
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: InputDecorator(
                      decoration: const InputDecoration(labelText: '核验状态', isDense: true),
                      child: DropdownButtonHideUnderline(
                        child: DropdownButton<String>(
                          key: const Key('connector_verified_dropdown'),
                          value: _verifiedStatus,
                          isExpanded: true,
                          isDense: true,
                          items: const [
                            DropdownMenuItem(value: 'unverified', child: Text('未核验')),
                            DropdownMenuItem(value: 'field_verified', child: Text('现场核验')),
                            DropdownMenuItem(value: 'platform_verified', child: Text('平台核验')),
                          ],
                          onChanged: _busy
                              ? null
                              : (value) => setState(() => _verifiedStatus = value ?? 'unverified'),
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: TextField(
                      controller: _accessRestriction,
                      maxLength: 64,
                      decoration: const InputDecoration(
                        labelText: '访问限制（可选）',
                        counterText: '',
                        isDense: true,
                      ),
                    ),
                  ),
                ],
              ),
              if (_error != null) ...[
                const SizedBox(height: 6),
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
          key: const Key('connector_submit'),
          onPressed: _busy || floors.length < 2 ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(widget.connector == null ? '创建连接器' : '保存'),
        ),
      ],
    );
  }

  Widget _compactSwitch(
    String key,
    String label,
    bool value,
    void Function(bool) onChanged,
  ) {
    return SizedBox(
      width: 132,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Transform.scale(
            scale: 0.8,
            child: Switch(
              key: Key(key),
              value: value,
              onChanged: _busy ? null : (next) => setState(() => onChanged(next)),
            ),
          ),
          Flexible(
            child: Text(label, style: const TextStyle(fontSize: 12)),
          ),
        ],
      ),
    );
  }
}

// ---- 楼层底图上传与校准（详细设计 10.5 P1）----

const Map<String, String> _floorPlanMimeLabels = <String, String>{
  'image/jpeg': 'JPG',
  'image/png': 'PNG',
  'image/webp': 'WebP',
};
const int _maxFloorPlanBytes = 20 * 1024 * 1024;

String _floorPlanMime(PickedFile file) {
  var mime = file.mime.split(';').first.trim().toLowerCase();
  if (mime == 'image/jpg') {
    mime = 'image/jpeg';
  }
  if (_floorPlanMimeLabels.containsKey(mime)) {
    return mime;
  }
  final lower = file.name.toLowerCase();
  if (lower.endsWith('.png')) {
    return 'image/png';
  }
  if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) {
    return 'image/jpeg';
  }
  if (lower.endsWith('.webp')) {
    return 'image/webp';
  }
  return mime;
}

String _sanitizeFloorPlanName(String raw) {
  var name = raw.trim();
  final cut = name.lastIndexOf(RegExp(r'[/\\]'));
  if (cut >= 0) {
    name = name.substring(cut + 1);
  }
  if (name.isEmpty || name == '.' || name == '..') {
    name = 'floor_plan.png';
  }
  if (name.length > 255) {
    name = name.substring(name.length - 255);
  }
  return name;
}

String _formatPlacementNumber(double value) {
  final text = value.toStringAsFixed(2);
  if (!text.contains('.')) {
    return text;
  }
  return text.replaceFirst(RegExp(r'\.?0+$'), '');
}

double _roundPlacement(double value) => (value * 100).roundToDouble() / 100;

Future<void> showBaseMapDialog(
  BuildContext context,
  IndoorEditorState editor,
  FloorInfo floor,
) {
  return showDialog<void>(
    context: context,
    builder: (_) => _BaseMapDialog(editor: editor, floorId: floor.id),
  );
}

class _BaseMapDialog extends StatefulWidget {
  const _BaseMapDialog({required this.editor, required this.floorId});

  final IndoorEditorState editor;
  final String floorId;

  @override
  State<_BaseMapDialog> createState() => _BaseMapDialogState();
}

class _BaseMapDialogState extends State<_BaseMapDialog> {
  late final TextEditingController _width;
  late final TextEditingController _height;
  late final TextEditingController _rotation;
  late final TextEditingController _centerX;
  late final TextEditingController _centerY;
  bool _lockAspect = true;
  bool _busy = false;
  String? _error;
  String? _syncedKey;

  IndoorEditorState get _editor => widget.editor;

  FloorInfo? get _currentFloor {
    for (final floor in _editor.floors) {
      if (floor.id == widget.floorId) {
        return floor;
      }
    }
    return null;
  }

  @override
  void initState() {
    super.initState();
    _width = TextEditingController();
    _height = TextEditingController();
    _rotation = TextEditingController();
    _centerX = TextEditingController();
    _centerY = TextEditingController();
    _editor.addListener(_onEditorChanged);
    _syncFromEditor();
  }

  @override
  void dispose() {
    _editor.removeListener(_onEditorChanged);
    _width.dispose();
    _height.dispose();
    _rotation.dispose();
    _centerX.dispose();
    _centerY.dispose();
    super.dispose();
  }

  String _editorKey(FloorInfo? floor) {
    final image = _editor.baseMapImage;
    return '${floor?.id}|${floor?.baseAttachmentId}|${floor?.version}|${image?.width}x${image?.height}';
  }

  void _onEditorChanged() {
    if (!mounted) {
      return;
    }
    final floor = _currentFloor;
    final key = _editorKey(floor);
    if (key != _syncedKey) {
      _syncedKey = key;
      _syncFromEditor();
    }
    setState(() {});
  }

  void _syncFromEditor() {
    final placement = _editor.activeBaseMapPlacement;
    if (placement == null) {
      _width.text = '';
      _height.text = '';
      _rotation.text = '';
      _centerX.text = '';
      _centerY.text = '';
      return;
    }
    _width.text = _formatPlacementNumber(placement.widthM);
    _height.text = _formatPlacementNumber(placement.heightM);
    _rotation.text = _formatPlacementNumber(placement.rotationDeg);
    _centerX.text = _formatPlacementNumber(placement.centerX);
    _centerY.text = _formatPlacementNumber(placement.centerY);
  }

  double? get _imageAspect {
    final image = _editor.baseMapImage;
    if (image != null && image.width > 0) {
      return image.height / image.width;
    }
    final placement = _editor.activeBaseMapPlacement;
    if (placement != null && placement.widthM > 0) {
      return placement.heightM / placement.widthM;
    }
    return null;
  }

  void _syncHeightFromWidth() {
    if (!_lockAspect) {
      return;
    }
    final ratio = _imageAspect;
    final width = double.tryParse(_width.text.trim());
    if (ratio == null || width == null || width <= 0) {
      return;
    }
    _height.text = _formatPlacementNumber(width * ratio);
  }

  bool _isBound(FloorInfo? floor) =>
      floor?.baseAttachmentId != null && floor!.baseAttachmentId!.isNotEmpty;

  Future<void> _pickAndUpload() async {
    if (_busy) {
      return;
    }
    setState(() => _error = null);
    PickedFile? file;
    try {
      file = await pickImageFile();
    } on UnsupportedError catch (error) {
      if (mounted) {
        setState(() => _error = error.message ?? '当前平台暂不支持选择底图文件');
      }
      return;
    } catch (error) {
      if (mounted) {
        setState(() => _error = '选择文件失败：$error');
      }
      return;
    }
    if (file == null || !mounted) {
      return;
    }
    if (file.bytes.isEmpty) {
      setState(() => _error = '所选文件为空');
      return;
    }
    if (file.bytes.length > _maxFloorPlanBytes) {
      setState(() => _error = '底图图片不能超过 20MB');
      return;
    }
    final mime = _floorPlanMime(file);
    if (!_floorPlanMimeLabels.containsKey(mime)) {
      setState(() => _error = '仅支持 JPG / PNG / WebP 图片');
      return;
    }
    final floor = _currentFloor;
    if (floor == null) {
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _editor.uploadFloorPlan(
        floor,
        bytes: file.bytes,
        filename: _sanitizeFloorPlanName(file.name),
        mime: mime,
      );
      if (!mounted) {
        return;
      }
      _syncedKey = _editorKey(_currentFloor);
      _syncFromEditor();
      setState(() => _busy = false);
    } catch (error) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = friendlyError(error);
        });
      }
    }
  }

  Future<void> _save() async {
    final floor = _currentFloor;
    if (floor == null) {
      return;
    }
    if (!_isBound(floor)) {
      setState(() => _error = '请先选择平面图图片');
      return;
    }
    final width = double.tryParse(_width.text.trim());
    final height = double.tryParse(_height.text.trim());
    final rotation = double.tryParse(_rotation.text.trim());
    final centerX = double.tryParse(_centerX.text.trim());
    final centerY = double.tryParse(_centerY.text.trim());
    if (width == null ||
        height == null ||
        rotation == null ||
        centerX == null ||
        centerY == null) {
      setState(() => _error = '请填写完整的数字（尺寸、旋转、中心位置）');
      return;
    }
    if (!width.isFinite ||
        !height.isFinite ||
        !rotation.isFinite ||
        !centerX.isFinite ||
        !centerY.isFinite ||
        width <= 0 ||
        height <= 0) {
      setState(() => _error = '底图宽高须为正数');
      return;
    }
    if (rotation < -360 || rotation > 360) {
      setState(() => _error = '旋转角度须在 -360° ~ 360° 之间');
      return;
    }
    final ratio = _imageAspect;
    final effectiveHeight = _lockAspect && ratio != null ? width * ratio : height;
    final placement = BaseMapPlacement(
      centerX: _roundPlacement(centerX),
      centerY: _roundPlacement(centerY),
      widthM: _roundPlacement(width),
      heightM: _roundPlacement(effectiveHeight),
      rotationDeg: _roundPlacement(rotation),
    );
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _editor.updateFloorBaseMap(floor, placement);
      if (!mounted) {
        return;
      }
      _syncedKey = _editorKey(_currentFloor);
      _syncFromEditor();
      setState(() => _busy = false);
      Navigator.of(context).maybePop();
    } catch (error) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = friendlyError(error);
        });
      }
    }
  }

  Future<void> _remove() async {
    final floor = _currentFloor;
    if (floor == null) {
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _editor.removeFloorPlan(floor);
      if (!mounted) {
        return;
      }
      _syncedKey = _editorKey(_currentFloor);
      _syncFromEditor();
      setState(() => _busy = false);
    } catch (error) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = friendlyError(error);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final floor = _currentFloor;
    final bound = _isBound(floor);
    final placement = _editor.activeBaseMapPlacement;
    final bytes = _editor.baseMapBytes;
    final canEdit = bound && placement != null;
    final fieldsEnabled = canEdit && !_busy;
    return AlertDialog(
      title: const Text('楼层底图与校准'),
      content: SizedBox(
        width: 520,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                floor == null
                    ? '楼层不存在'
                    : '楼层：${floor.name}（level_index ${floor.levelIndex}）',
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 12),
              if (!bound) ...[
                Text(
                  '导入有权使用的建筑平面图作为参考底图，上传后可按比例、方向和位置校准；图片本身不自动构成准确的空间数据。',
                  style: TextStyle(
                    fontSize: 12,
                    color: scheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 12),
                Align(
                  alignment: Alignment.centerLeft,
                  child: FilledButton.icon(
                    key: const Key('base_map_pick_button'),
                    onPressed: _busy || floor == null ? null : _pickAndUpload,
                    icon: const Icon(Icons.upload_file_outlined, size: 18),
                    label: const Text('选择平面图'),
                  ),
                ),
              ] else ...[
                Container(
                  height: 170,
                  decoration: BoxDecoration(
                    color: scheme.surfaceContainerLow,
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: scheme.outlineVariant),
                  ),
                  clipBehavior: Clip.antiAlias,
                  child: Center(
                    child: _editor.baseMapLoading && bytes == null
                        ? const CircularProgressIndicator(strokeWidth: 2)
                        : bytes != null
                        ? Image.memory(
                            bytes,
                            key: const Key('base_map_preview'),
                            fit: BoxFit.contain,
                          )
                        : Text(
                            _editor.baseMapError ?? '底图加载失败',
                            style: TextStyle(color: scheme.error, fontSize: 12),
                          ),
                  ),
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        _editor.baseMapImage != null
                            ? '已绑定底图：${_editor.baseMapImage!.width}×${_editor.baseMapImage!.height} px'
                            : (_editor.baseMapError ?? '已绑定底图'),
                        style: TextStyle(
                          fontSize: 11,
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                    ),
                    TextButton.icon(
                      key: const Key('base_map_replace_button'),
                      onPressed: _busy ? null : _pickAndUpload,
                      icon: const Icon(Icons.swap_horiz, size: 16),
                      label: const Text('更换底图'),
                    ),
                    TextButton.icon(
                      key: const Key('base_map_remove_button'),
                      onPressed: _busy ? null : _remove,
                      icon: const Icon(Icons.delete_outline, size: 16),
                      label: const Text('移除底图'),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                if (_editor.baseMapLoading && bytes == null)
                  Text(
                    '正在加载底图…',
                    style: TextStyle(
                      fontSize: 12,
                      color: scheme.onSurfaceVariant,
                    ),
                  )
                else if (placement == null)
                  Text(
                    '底图尚未就绪，无法校准',
                    style: TextStyle(color: scheme.error, fontSize: 12),
                  ),
                AbsorbPointer(
                  absorbing: !fieldsEnabled,
                  child: Opacity(
                    opacity: fieldsEnabled ? 1 : 0.55,
                    child: Column(
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: TextField(
                                key: const Key('base_map_width_field'),
                                controller: _width,
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                    ),
                                onChanged: (_) => _syncHeightFromWidth(),
                                decoration: const InputDecoration(
                                  labelText: '底图宽（米，比例）',
                                  helperText: '对应图片原始宽度',
                                ),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: TextField(
                                key: const Key('base_map_height_field'),
                                controller: _height,
                                readOnly: _lockAspect,
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                    ),
                                decoration: const InputDecoration(
                                  labelText: '底图高（米）',
                                ),
                              ),
                            ),
                          ],
                        ),
                        CheckboxListTile(
                          key: const Key('base_map_lock_aspect'),
                          value: _lockAspect,
                          onChanged: _busy
                              ? null
                              : (value) {
                                  setState(() => _lockAspect = value ?? true);
                                  if (_lockAspect) {
                                    _syncHeightFromWidth();
                                  }
                                },
                          title: const Text('锁定原始宽高比'),
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          controlAffinity: ListTileControlAffinity.leading,
                        ),
                        Row(
                          children: [
                            Expanded(
                              child: TextField(
                                key: const Key('base_map_rotation_field'),
                                controller: _rotation,
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                      signed: true,
                                    ),
                                decoration: const InputDecoration(
                                  labelText: '旋转（°，逆时针）',
                                ),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: TextField(
                                key: const Key('base_map_center_x_field'),
                                controller: _centerX,
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                      signed: true,
                                    ),
                                decoration: const InputDecoration(
                                  labelText: '中心 X（米）',
                                ),
                              ),
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: TextField(
                                key: const Key('base_map_center_y_field'),
                                controller: _centerY,
                                keyboardType:
                                    const TextInputType.numberWithOptions(
                                      decimal: true,
                                      signed: true,
                                    ),
                                decoration: const InputDecoration(
                                  labelText: '中心 Y（米）',
                                ),
                              ),
                            ),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              ],
              if (_error != null) ...[
                const SizedBox(height: 10),
                Text(
                  _error!,
                  key: const Key('base_map_error'),
                  style: TextStyle(color: scheme.error, fontSize: 12),
                ),
              ],
              if (_busy) ...[
                const SizedBox(height: 10),
                const LinearProgressIndicator(minHeight: 2),
              ],
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          key: const Key('base_map_close_button'),
          onPressed: _busy ? null : () => Navigator.of(context).maybePop(),
          child: const Text('关闭'),
        ),
        if (bound)
          FilledButton(
            key: const Key('base_map_save_button'),
            onPressed: _busy || !canEdit ? null : _save,
            child: const Text('保存校准'),
          ),
      ],
    );
  }
}

// ---- 自定义室内对象/区域（P1，走 8.2 通用对象）----

String _kindDefaultCode(String geometryKind) {
  switch (geometryKind) {
    case 'line':
      return 'path';
    case 'point':
      return 'poi_indoor';
    case 'polygon':
    default:
      return 'zone';
  }
}

String _kindDefaultName(String geometryKind) {
  switch (geometryKind) {
    case 'line':
      return '路径';
    case 'point':
      return '室内点';
    case 'polygon':
    default:
      return '区域';
  }
}

String _geometryKindLabel(String geometryKind) {
  switch (geometryKind) {
    case 'point':
      return '点';
    case 'line':
      return '线';
    case 'polygon':
      return '面';
    default:
      return geometryKind;
  }
}

/// 选择或快速创建用于绘制自定义对象/区域的对象类型。
Future<ObjectType?> showIndoorCustomTypeDialog(
  BuildContext context,
  IndoorEditorState editor,
  String geometryKind,
) {
  return showDialog<ObjectType>(
    context: context,
    builder: (_) =>
        _IndoorCustomTypeDialog(editor: editor, geometryKind: geometryKind),
  );
}

class _IndoorCustomTypeDialog extends StatefulWidget {
  const _IndoorCustomTypeDialog({
    required this.editor,
    required this.geometryKind,
  });

  final IndoorEditorState editor;
  final String geometryKind;

  @override
  State<_IndoorCustomTypeDialog> createState() => _IndoorCustomTypeDialogState();
}

class _IndoorCustomTypeDialogState extends State<_IndoorCustomTypeDialog> {
  late final TextEditingController _code;
  late final TextEditingController _name;
  String? _typeId;
  bool _creating = false;
  bool _busy = false;
  String? _error;

  IndoorEditorState get _editor => widget.editor;

  List<ObjectType> get _matching {
    final kind = widget.geometryKind;
    return _editor.projectTypes
        .where(
          (type) => type.geometryKind == kind || type.geometryKind == 'any',
        )
        .toList();
  }

  @override
  void initState() {
    super.initState();
    _code = TextEditingController(text: _kindDefaultCode(widget.geometryKind));
    _name = TextEditingController(text: _kindDefaultName(widget.geometryKind));
    final matching = _matching;
    if (matching.isNotEmpty) {
      _typeId = matching.first.id;
    } else {
      _creating = true;
    }
  }

  @override
  void dispose() {
    _code.dispose();
    _name.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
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
        final created = await _editor.createObjectType(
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
    for (final type in _matching) {
      if (type.id == typeId) {
        Navigator.of(context).pop(type);
        return;
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final matching = _matching;
    return AlertDialog(
      title: Text('绘制${_geometryKindLabel(widget.geometryKind)} · 选择对象类型'),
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
                      key: const Key('indoor_custom_type_dropdown'),
                      value: _typeId,
                      isExpanded: true,
                      items: matching
                          .map(
                            (type) => DropdownMenuItem<String>(
                              value: type.id,
                              child: Text(
                                '${type.name}（${_geometryKindLabel(type.geometryKind)}）',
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
                    key: const Key('indoor_custom_type_new_button'),
                    onPressed: _busy
                        ? null
                        : () => setState(() {
                            _creating = true;
                            _code.text = _kindDefaultCode(widget.geometryKind);
                            _name.text = _kindDefaultName(widget.geometryKind);
                          }),
                    icon: const Icon(Icons.add, size: 16),
                    label: const Text('新建类型'),
                  ),
                ),
              ] else ...[
                Text(
                  '还没有可用的「${_geometryKindLabel(widget.geometryKind)}」类型，将先创建一个自定义对象类型。',
                  style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        key: const Key('indoor_custom_type_code'),
                        controller: _code,
                        decoration: const InputDecoration(
                          labelText: '类型编码',
                          helperText: '字母开头，如 zone / path',
                        ),
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: TextField(
                        key: const Key('indoor_custom_type_name'),
                        controller: _name,
                        decoration: const InputDecoration(labelText: '类型名称'),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Text(
                  '几何类型：${_geometryKindLabel(widget.geometryKind)}',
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
          key: const Key('indoor_custom_type_cancel'),
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('indoor_custom_type_submit'),
          onPressed: _busy ? null : _submit,
          child: const Text('确定'),
        ),
      ],
    );
  }
}

/// 自定义室内对象/区域的新建与属性编辑（名称/描述）。
Future<MapObject?> showCustomObjectDialog(
  BuildContext context,
  IndoorEditorState editor, {
  required String objectTypeId,
  MapObject? object,
  Map<String, dynamic>? localGeometry,
}) {
  return showDialog<MapObject>(
    context: context,
    builder: (_) => _CustomObjectDialog(
      editor: editor,
      objectTypeId: objectTypeId,
      object: object,
      localGeometry: localGeometry,
    ),
  );
}

class _CustomObjectDialog extends StatefulWidget {
  const _CustomObjectDialog({
    required this.editor,
    required this.objectTypeId,
    this.object,
    this.localGeometry,
  });

  final IndoorEditorState editor;
  final String objectTypeId;
  final MapObject? object;
  final Map<String, dynamic>? localGeometry;

  @override
  State<_CustomObjectDialog> createState() => _CustomObjectDialogState();
}

class _CustomObjectDialogState extends State<_CustomObjectDialog> {
  late final TextEditingController _name;
  late final TextEditingController _description;
  bool _busy = false;
  String? _error;

  bool get _isEdit => widget.object != null;

  @override
  void initState() {
    super.initState();
    final object = widget.object;
    _name = TextEditingController(text: object?.name ?? '');
    _description = TextEditingController(text: object?.description ?? '');
  }

  @override
  void dispose() {
    _name.dispose();
    _description.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final name = _name.text.trim();
    if (name.isEmpty) {
      setState(() => _error = '请输入对象名称');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final object = widget.object;
      if (object == null) {
        final localGeometry = widget.localGeometry;
        if (localGeometry == null) {
          throw const ApiException(
            statusCode: 422,
            code: 'VALIDATION_ERROR',
            message: '缺少对象几何',
          );
        }
        final created = await widget.editor.createCustomObject(
          objectTypeId: widget.objectTypeId,
          name: name,
          description: _description.text.trim(),
          localGeometry: localGeometry,
        );
        if (mounted) {
          Navigator.of(context).pop(created);
        }
      } else {
        final updated = await widget.editor.updateCustomObjectAttrs(
          object,
          name: name,
          description: _description.text.trim(),
        );
        if (mounted) {
          Navigator.of(context).pop(updated);
        }
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          _busy = false;
          _error = friendlyError(error);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final typeName = widget.editor.customTypeName(widget.objectTypeId) ?? '自定义对象';
    return AlertDialog(
      title: Text(_isEdit ? '编辑自定义对象' : '新建自定义对象'),
      content: SizedBox(
        width: 420,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                '对象类型：$typeName',
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
              ),
              const SizedBox(height: 12),
              TextField(
                key: const Key('custom_object_name_field'),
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
                key: const Key('custom_object_desc_field'),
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
      ),
      actions: [
        TextButton(
          key: const Key('custom_object_cancel'),
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
          child: const Text('取消'),
        ),
        FilledButton(
          key: const Key('custom_object_submit'),
          onPressed: _busy ? null : _submit,
          child: _busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(_isEdit ? '保存' : '创建'),
        ),
      ],
    );
  }
}
