import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/models/layer.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/dialogs.dart';
import 'package:geozone_frontend/ui/widgets/status_widgets.dart';

/// 图层页（接口 6.x）：列表、默认可见开关（乐观锁）、新建、删除（空图层）。
class LayersTab extends StatelessWidget {
  const LayersTab({super.key});

  Future<void> _toggleVisibility(
    BuildContext context,
    AppState state,
    MapLayer layer,
    bool value,
  ) async {
    try {
      await state.updateLayerVisibility(layer, value);
      if (context.mounted) {
        showSnack(context, value ? '图层已设为默认可见' : '图层已设为默认隐藏');
      }
    } catch (error) {
      if (context.mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _delete(
    BuildContext context,
    AppState state,
    MapLayer layer,
  ) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '删除图层',
      message: '确认删除图层「${layer.name}」？图层下存在对象时无法删除。',
      confirmLabel: '删除',
      destructive: true,
    );
    if (!confirmed || !context.mounted) {
      return;
    }
    try {
      await state.deleteLayer(layer);
      if (context.mounted) {
        showSnack(context, '图层已删除');
      }
    } catch (error) {
      if (context.mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = AppScope.of(context);
    final scheme = Theme.of(context).colorScheme;
    final project = state.selectedProject;
    if (project == null) {
      return const EmptyState(
        icon: Icons.layers_outlined,
        title: '还没有选择项目',
        subtitle: '选择或创建一个项目后管理图层',
      );
    }
    final layers = state.layers;
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Text(
                '图层管理',
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(width: 8),
              Text(
                '${layers.length}',
                style: TextStyle(fontSize: 12, color: scheme.outline),
              ),
              const Spacer(),
              FilledButton.tonalIcon(
                key: const Key('new_layer_button'),
                onPressed: () => showCreateLayerDialog(context),
                icon: const Icon(Icons.add, size: 18),
                label: const Text('新建图层'),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            '默认可见开关用于控制初始展示状态，修改带乐观锁版本号；删除仅允许空图层。',
            style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
          ),
          const SizedBox(height: 10),
          Expanded(
            child: layers.isEmpty
                ? const EmptyState(
                    icon: Icons.layers_clear_outlined,
                    title: '还没有图层',
                    subtitle: '创建图层后可在新建对象时归类，并统一管理显隐样式',
                  )
                : Card(
                    clipBehavior: Clip.antiAlias,
                    child: ListView.separated(
                      itemCount: layers.length,
                      separatorBuilder: (_, _) => const Divider(height: 1),
                      itemBuilder: (context, index) {
                        final layer = layers[index];
                        return ListTile(
                          leading: CircleAvatar(
                            radius: 18,
                            backgroundColor: scheme.primaryContainer,
                            child: Icon(
                              Icons.layers,
                              size: 18,
                              color: scheme.onPrimaryContainer,
                            ),
                          ),
                          title: Text(
                            layer.name,
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                          subtitle: Text(
                            '顺序 ${layer.orderIndex + 1} · 版本 v${layer.version} · '
                            '${layer.defaultVisible ? '默认显示' : '默认隐藏'}',
                            style: const TextStyle(fontSize: 12),
                          ),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Switch(
                                value: layer.defaultVisible,
                                onChanged: (value) =>
                                    _toggleVisibility(context, state, layer, value),
                              ),
                              IconButton(
                                tooltip: '删除图层',
                                icon: const Icon(Icons.delete_outline),
                                onPressed: () => _delete(context, state, layer),
                              ),
                            ],
                          ),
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
