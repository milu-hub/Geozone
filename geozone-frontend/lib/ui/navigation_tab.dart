import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/formatters.dart';
import 'package:geozone_frontend/models/map_object.dart';
import 'package:geozone_frontend/models/navigation.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/status_widgets.dart';

/// 导航页（接口 12.1/12.3/12.4）：起终点对象选择、步行/车辆/无障碍规划、历史记录。
class NavigationTab extends StatelessWidget {
  const NavigationTab({super.key, required this.onOpenTab});

  final ValueChanged<int> onOpenTab;

  Future<void> _plan(BuildContext context, AppState state) async {
    try {
      final plan = await state.planRoute();
      if (context.mounted) {
        showSnack(context, '规划成功：${formatDistance(plan.distanceM)}');
      }
    } catch (error) {
      if (context.mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _deleteHistory(
    BuildContext context,
    AppState state,
    NavigationHistoryItem item,
  ) async {
    try {
      await state.deleteHistory(item.id);
      if (context.mounted) {
        showSnack(context, '已删除该条导航记录');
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
        icon: Icons.navigation_outlined,
        title: '还没有选择项目',
        subtitle: '选择或创建一个项目后，可基于项目对象规划路线',
      );
    }
    final objects = state.objects;
    final originValue = objects.any((object) => object.id == state.navOriginId)
        ? state.navOriginId!
        : '';
    final destinationValue =
        objects.any((object) => object.id == state.navDestinationId)
        ? state.navDestinationId!
        : '';
    final canPlan =
        originValue.isNotEmpty &&
        destinationValue.isNotEmpty &&
        originValue != destinationValue;
    final plan = state.lastPlan;

    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 920),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                '路线规划',
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 10),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Row(
                        children: [
                          Expanded(
                            child: _EndpointDropdown(
                              key: const Key('nav_origin_dropdown'),
                              label: '起点对象',
                              value: originValue,
                              objects: objects,
                              typeName: state.objectTypeName,
                              onChanged: (value) {
                                if (value.isNotEmpty) {
                                  state.setNavigationEndpoint(
                                    asOrigin: true,
                                    objectId: value,
                                  );
                                }
                              },
                            ),
                          ),
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 6),
                            child: IconButton(
                              tooltip: '交换起终点',
                              onPressed: canPlan
                                  ? state.swapNavigationEndpoints
                                  : null,
                              icon: const Icon(Icons.swap_vert),
                            ),
                          ),
                          Expanded(
                            child: _EndpointDropdown(
                              key: const Key('nav_destination_dropdown'),
                              label: '终点对象',
                              value: destinationValue,
                              objects: objects,
                              typeName: state.objectTypeName,
                              onChanged: (value) {
                                if (value.isNotEmpty) {
                                  state.setNavigationEndpoint(
                                    asOrigin: false,
                                    objectId: value,
                                  );
                                }
                              },
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 14),
                      Wrap(
                        spacing: 12,
                        runSpacing: 8,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          SegmentedButton<String>(
                            segments: const <ButtonSegment<String>>[
                              ButtonSegment<String>(
                                value: 'foot',
                                label: Text('步行'),
                                icon: Icon(Icons.directions_walk, size: 18),
                              ),
                              ButtonSegment<String>(
                                value: 'vehicle',
                                label: Text('车辆'),
                                icon: Icon(Icons.directions_car_outlined, size: 18),
                              ),
                            ],
                            selected: <String>{state.travelMode},
                            onSelectionChanged: (selection) =>
                                state.setTravelMode(selection.first),
                          ),
                          FilterChip(
                            label: const Text('仅无障碍路线'),
                            avatar: const Icon(Icons.accessible, size: 18),
                            selected: state.accessibleOnly,
                            onSelected: state.setAccessibleOnly,
                          ),
                          if (state.navOriginId != null ||
                              state.navDestinationId != null)
                            TextButton(
                              onPressed: state.clearNavigationEndpoints,
                              child: const Text('清空选择'),
                            ),
                        ],
                      ),
                      const SizedBox(height: 12),
                      Row(
                        children: [
                          FilledButton.icon(
                            key: const Key('plan_button'),
                            onPressed: canPlan && !state.planning
                                ? () => _plan(context, state)
                                : null,
                            icon: state.planning
                                ? const SizedBox(
                                    width: 16,
                                    height: 16,
                                    child: CircularProgressIndicator(
                                      strokeWidth: 2,
                                    ),
                                  )
                                : const Icon(Icons.navigation, size: 18),
                            label: Text(state.planning ? '规划中…' : '开始规划'),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: Text(
                              objects.isEmpty
                                  ? '当前项目暂无对象，请先在地图页新建对象'
                                  : '共 ${objects.length} 个可选对象',
                              style: TextStyle(
                                fontSize: 12,
                                color: scheme.onSurfaceVariant,
                              ),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 12),
              if (plan == null)
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Text(
                      '选择起点与终点对象后点击「开始规划」，结果会显示距离、分段步骤与告警，并同步绘制在地图页。',
                      style: TextStyle(
                        fontSize: 13,
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ),
                )
              else
                _buildPlanCard(context, state, plan),
              const SizedBox(height: 16),
              Row(
                children: [
                  Text(
                    '导航历史',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    '${state.history.length}',
                    style: TextStyle(fontSize: 12, color: scheme.outline),
                  ),
                  const Spacer(),
                  IconButton(
                    tooltip: '刷新历史',
                    onPressed: () async {
                      try {
                        await state.reloadHistory();
                      } catch (error) {
                        if (context.mounted) {
                          showSnack(context, friendlyError(error), error: true);
                        }
                      }
                    },
                    icon: const Icon(Icons.refresh),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Card(
                clipBehavior: Clip.antiAlias,
                child: state.history.isEmpty
                    ? Padding(
                        padding: const EdgeInsets.all(16),
                        child: Text(
                          '还没有导航记录',
                          style: TextStyle(
                            fontSize: 13,
                            color: scheme.onSurfaceVariant,
                          ),
                        ),
                      )
                    : ListView.separated(
                        shrinkWrap: true,
                        physics: const NeverScrollableScrollPhysics(),
                        itemCount: state.history.length,
                        separatorBuilder: (_, _) => const Divider(height: 1),
                        itemBuilder: (context, index) {
                          final item = state.history[index];
                          final distance = item.distanceM;
                          final stepCount =
                              item.resultSummary?['step_count']?.toString() ?? '—';
                          return ListTile(
                            leading: const Icon(Icons.history),
                            title: Text(
                              distance != null
                                  ? '${formatDistance(distance)} · $stepCount 步'
                                  : '导航记录',
                              style: const TextStyle(fontSize: 14),
                            ),
                            subtitle: Text(
                              '${travelModeLabel(item.travelMode)}'
                              '${item.accessibleOnly ? ' · 无障碍' : ''}'
                              ' · ${formatDateTime(item.createdAt)}',
                              style: const TextStyle(fontSize: 12),
                            ),
                            trailing: IconButton(
                              tooltip: '删除记录',
                              icon: const Icon(Icons.delete_outline, size: 20),
                              onPressed: () => _deleteHistory(context, state, item),
                            ),
                          );
                        },
                      ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildPlanCard(
    BuildContext context,
    AppState state,
    NavigationPlan plan,
  ) {
    final scheme = Theme.of(context).colorScheme;
    return Card(
      key: const Key('plan_result_card'),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Icon(Icons.route, color: scheme.primary),
                const SizedBox(width: 8),
                Text(
                  '路线方案',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const Spacer(),
                Text(
                  formatDistance(plan.distanceM),
                  style: Theme.of(context).textTheme.titleLarge?.copyWith(
                    color: scheme.primary,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ],
            ),
            if (plan.warnings.isNotEmpty) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: scheme.tertiaryContainer.withValues(alpha: 0.55),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final warning in plan.warnings)
                      Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Icon(Icons.warning_amber_rounded, size: 16),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              warning,
                              style: const TextStyle(fontSize: 12),
                            ),
                          ),
                        ],
                      ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 10),
            if (plan.steps.isEmpty)
              Text(
                '本次路线没有分段步骤',
                style: TextStyle(fontSize: 12, color: scheme.onSurfaceVariant),
              )
            else
              for (var i = 0; i < plan.steps.length; i++)
                _buildStepTile(context, i + 1, plan.steps[i]),
            const SizedBox(height: 6),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: () => onOpenTab(0),
                icon: const Icon(Icons.map_outlined, size: 18),
                label: const Text('在地图页查看路线'),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildStepTile(BuildContext context, int index, NavigationStep step) {
    final scheme = Theme.of(context).colorScheme;
    final IconData icon;
    final String title;
    final String subtitle;
    switch (step.kind) {
      case 'connector':
        icon = Icons.swap_vert;
        title = '跨层连接器 · ${connectorTypeLabel(step.connectorType)}';
        subtitle = '${step.fromLevel ?? '?'} 层 → ${step.toLevel ?? '?'} 层';
      case 'indoor':
        icon = Icons.meeting_room_outlined;
        title = '室内路段';
        subtitle = step.floorId != null
            ? '楼层 ${shortId(step.floorId!)}'
            : '楼层本地坐标';
      case 'outdoor':
      default:
        icon = Icons.timeline;
        title = '室外路段';
        subtitle = '${step.outdoorPoints.length} 个坐标节点';
    }
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          CircleAvatar(
            radius: 13,
            backgroundColor: scheme.primaryContainer,
            child: Text(
              '$index',
              style: TextStyle(
                fontSize: 11,
                color: scheme.onPrimaryContainer,
              ),
            ),
          ),
          const SizedBox(width: 10),
          Icon(icon, size: 18, color: scheme.primary),
          const SizedBox(width: 8),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: const TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                Text(
                  subtitle,
                  style: TextStyle(
                    fontSize: 11,
                    color: scheme.onSurfaceVariant,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _EndpointDropdown extends StatelessWidget {
  const _EndpointDropdown({
    super.key,
    required this.label,
    required this.value,
    required this.objects,
    required this.typeName,
    required this.onChanged,
  });

  final String label;
  final String value;
  final List<MapObject> objects;
  final String Function(MapObject object) typeName;
  final ValueChanged<String> onChanged;

  @override
  Widget build(BuildContext context) {
    // 同一对象不能同时作为起终点时，如果已选为另一端点则从候选中隐藏。
    final available = objects;
    final effectiveValue =
        value.isNotEmpty && available.any((object) => object.id == value)
        ? value
        : '';
    return InputDecorator(
      decoration: InputDecoration(labelText: label),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<String>(
          value: effectiveValue,
          isExpanded: true,
          isDense: true,
          items: [
            const DropdownMenuItem<String>(
              value: '',
              child: Text('请选择对象'),
            ),
            ...available.map(
              (object) => DropdownMenuItem<String>(
                value: object.id,
                child: Text(
                  '${object.name}（${typeName(object)}）',
                  overflow: TextOverflow.ellipsis,
                ),
              ),
            ),
          ],
          onChanged: (next) {
            if (next != null) {
              onChanged(next);
            }
          },
        ),
      ),
    );
  }
}
