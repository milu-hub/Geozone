import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/models/project.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/favorites_tab.dart';
import 'package:geozone_frontend/ui/layers_tab.dart';
import 'package:geozone_frontend/ui/map_tab.dart';
import 'package:geozone_frontend/ui/navigation_tab.dart';
import 'package:geozone_frontend/ui/profile_tab.dart';
import 'package:geozone_frontend/ui/widgets/dialogs.dart';
import 'package:geozone_frontend/ui/widgets/status_widgets.dart';

/// 主壳：宽屏（PC Web）左侧导航 + 顶栏 + 内容区；窄屏底部五项导航。
class HomeShell extends StatefulWidget {
  const HomeShell({super.key});

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  static const double _wideBreakpoint = 840;

  int _tabIndex = 0;

  void _switchTab(int index) {
    if (!mounted || index == _tabIndex) {
      return;
    }
    setState(() => _tabIndex = index);
  }

  Future<void> _selectProject(String projectId) async {
    final state = AppScope.read(context);
    MapProject? project;
    for (final item in state.projects) {
      if (item.id == projectId) {
        project = item;
        break;
      }
    }
    if (project == null) {
      return;
    }
    try {
      await state.selectProject(project);
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _refresh() async {
    final state = AppScope.read(context);
    try {
      await state.reloadAll();
      if (mounted) {
        showSnack(context, '已刷新');
      }
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _openFavoriteObject(String objectId) async {
    final state = AppScope.read(context);
    try {
      await state.openObject(objectId);
      _switchTab(0);
    } catch (error) {
      if (mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  List<Widget> _buildPages(AppState state) {
    return <Widget>[
      MapTab(
        key: ValueKey('map-${state.selectedProject?.id ?? 'none'}'),
        onOpenTab: _switchTab,
      ),
      FavoritesTab(onOpenObject: _openFavoriteObject),
      NavigationTab(onOpenTab: _switchTab),
      const LayersTab(),
      const ProfileTab(),
    ];
  }

  static const List<NavigationDestination> _bottomDestinations =
      <NavigationDestination>[
        NavigationDestination(
          icon: Icon(Icons.map_outlined),
          selectedIcon: Icon(Icons.map),
          label: '地图',
        ),
        NavigationDestination(
          icon: Icon(Icons.star_outline),
          selectedIcon: Icon(Icons.star),
          label: '收藏',
        ),
        NavigationDestination(
          icon: Icon(Icons.navigation_outlined),
          selectedIcon: Icon(Icons.navigation),
          label: '导航',
        ),
        NavigationDestination(
          icon: Icon(Icons.layers_outlined),
          selectedIcon: Icon(Icons.layers),
          label: '图层',
        ),
        NavigationDestination(
          icon: Icon(Icons.person_outline),
          selectedIcon: Icon(Icons.person),
          label: '我的',
        ),
      ];

  static const List<NavigationRailDestination> _railDestinations =
      <NavigationRailDestination>[
        NavigationRailDestination(
          icon: Icon(Icons.map_outlined),
          selectedIcon: Icon(Icons.map),
          label: Text('地图'),
        ),
        NavigationRailDestination(
          icon: Icon(Icons.star_outline),
          selectedIcon: Icon(Icons.star),
          label: Text('收藏'),
        ),
        NavigationRailDestination(
          icon: Icon(Icons.navigation_outlined),
          selectedIcon: Icon(Icons.navigation),
          label: Text('导航'),
        ),
        NavigationRailDestination(
          icon: Icon(Icons.layers_outlined),
          selectedIcon: Icon(Icons.layers),
          label: Text('图层'),
        ),
        NavigationRailDestination(
          icon: Icon(Icons.person_outline),
          selectedIcon: Icon(Icons.person),
          label: Text('我的'),
        ),
      ];

  @override
  Widget build(BuildContext context) {
    final state = AppScope.of(context);
    final pages = _buildPages(state);
    final width = MediaQuery.sizeOf(context).width;
    if (width >= _wideBreakpoint) {
      final extendedRail = width >= 1080;
      return Scaffold(
        body: Row(
          children: [
            _buildRail(context, state, extended: extendedRail),
            const VerticalDivider(width: 1),
            Expanded(
              child: Column(
                children: [
                  _buildTopBar(context, state),
                  const Divider(height: 1),
                  Expanded(
                    child: IndexedStack(index: _tabIndex, children: pages),
                  ),
                ],
              ),
            ),
          ],
        ),
      );
    }
    return Scaffold(
      appBar: AppBar(
        titleSpacing: 12,
        title: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.public, color: Theme.of(context).colorScheme.primary),
            const SizedBox(width: 8),
            const Text('GEOZONE', style: TextStyle(fontWeight: FontWeight.w800)),
          ],
        ),
        actions: [
          _buildCompactProjectMenu(context, state),
          IconButton(
            tooltip: '刷新',
            onPressed: _refresh,
            icon: const Icon(Icons.refresh),
          ),
          const SizedBox(width: 4),
        ],
      ),
      body: IndexedStack(index: _tabIndex, children: pages),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _tabIndex,
        onDestinationSelected: _switchTab,
        destinations: _bottomDestinations,
      ),
    );
  }

  Widget _buildRail(BuildContext context, AppState state, {required bool extended}) {
    final scheme = Theme.of(context).colorScheme;
    return NavigationRail(
      backgroundColor: scheme.surface,
      selectedIndex: _tabIndex,
      onDestinationSelected: _switchTab,
      extended: extended,
      minWidth: 72,
      minExtendedWidth: 208,
      labelType: extended ? null : NavigationRailLabelType.all,
      leading: Padding(
        padding: const EdgeInsets.symmetric(vertical: 14),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.public, color: scheme.primary, size: 28),
            if (extended) ...[
              const SizedBox(width: 8),
              const Text(
                'GEOZONE',
                style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16),
              ),
            ],
          ],
        ),
      ),
      destinations: _railDestinations,
    );
  }

  Widget _buildTopBar(BuildContext context, AppState state) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      height: 64,
      padding: const EdgeInsets.symmetric(horizontal: 16),
      color: scheme.surface,
      child: LayoutBuilder(
        builder: (context, constraints) {
          final showTitle = constraints.maxWidth >= 720;
          final showWorkspace = constraints.maxWidth >= 820;
          final selectorWidth = constraints.maxWidth >= 900 ? 260.0 : 170.0;
          final selected = state.selectedProject;
          return Row(
            children: [
              if (showTitle) ...[
                Text(
                  '工作台',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(width: 20),
              ],
              if (state.projects.isEmpty)
                Text(
                  '暂无项目',
                  style: TextStyle(color: scheme.onSurfaceVariant),
                )
              else
                SizedBox(
                  width: selectorWidth,
                  height: 40,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10),
                    decoration: BoxDecoration(
                      border: Border.all(color: scheme.outlineVariant),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Row(
                      children: [
                        Icon(
                          Icons.folder_open,
                          size: 18,
                          color: scheme.onSurfaceVariant,
                        ),
                        const SizedBox(width: 6),
                        Expanded(
                          child: DropdownButtonHideUnderline(
                            child: DropdownButton<String>(
                              key: const Key('project_selector'),
                              value: selected?.id,
                              isDense: true,
                              isExpanded: true,
                              items: state.projects
                                  .map(
                                    (project) => DropdownMenuItem<String>(
                                      value: project.id,
                                      child: Text(
                                        project.name,
                                        overflow: TextOverflow.ellipsis,
                                      ),
                                    ),
                                  )
                                  .toList(),
                              onChanged: (value) {
                                if (value != null) {
                                  _selectProject(value);
                                }
                              },
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              const SizedBox(width: 8),
              FilledButton.tonalIcon(
                key: const Key('new_project_button'),
                onPressed: () => showCreateProjectDialog(context),
                icon: const Icon(Icons.add, size: 18),
                label: const Text('新建项目'),
              ),
              IconButton(
                tooltip: '刷新数据',
                onPressed: _refresh,
                icon: const Icon(Icons.refresh),
              ),
              const Spacer(),
              if (showWorkspace && state.selectedWorkspace != null) ...[
                Chip(
                  avatar: Icon(
                    state.selectedWorkspace!.isPersonal
                        ? Icons.person_outline
                        : Icons.groups_outlined,
                    size: 16,
                  ),
                  label: Text(state.selectedWorkspace!.name),
                ),
                const SizedBox(width: 8),
              ],
              CircleAvatar(
                radius: 15,
                child: Text(
                  _initial(state.user?.nickname ?? state.user?.username ?? '?'),
                  style: const TextStyle(fontSize: 12),
                ),
              ),
              if (constraints.maxWidth >= 560) ...[
                const SizedBox(width: 8),
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 100),
                  child: Text(
                    state.user?.nickname ?? '',
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
            ],
          );
        },
      ),
    );
  }

  String _initial(String text) {
    final trimmed = text.trim();
    return trimmed.isEmpty ? '?' : trimmed.characters.first.toUpperCase();
  }

  Widget _buildCompactProjectMenu(BuildContext context, AppState state) {
    final selected = state.selectedProject;
    return PopupMenuButton<String>(
      tooltip: '切换项目',
      onSelected: (value) {
        if (value == '__new__') {
          showCreateProjectDialog(context);
        } else {
          _selectProject(value);
        }
      },
      itemBuilder: (menuContext) {
        return <PopupMenuEntry<String>>[
          for (final project in state.projects)
            PopupMenuItem<String>(
              value: project.id,
              child: Row(
                children: [
                  Icon(
                    project.id == selected?.id
                        ? Icons.radio_button_checked
                        : Icons.radio_button_unchecked,
                    size: 18,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      project.name,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                ],
              ),
            ),
          if (state.projects.isNotEmpty) const PopupMenuDivider(),
          const PopupMenuItem<String>(
            value: '__new__',
            child: Row(
              children: [
                Icon(Icons.add, size: 18),
                SizedBox(width: 8),
                Text('新建项目…'),
              ],
            ),
          ),
        ];
      },
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.folder_open, size: 18),
            const SizedBox(width: 4),
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 110),
              child: Text(
                selected?.name ?? '项目',
                overflow: TextOverflow.ellipsis,
              ),
            ),
            const Icon(Icons.arrow_drop_down),
          ],
        ),
      ),
    );
  }
}
