import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/models/workspace.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/dialogs.dart';
import 'package:geozone_frontend/ui/widgets/status_widgets.dart';

/// 我的页：用户资料、工作空间切换与创建团队空间、退出登录。
class ProfileTab extends StatelessWidget {
  const ProfileTab({super.key});

  Future<void> _selectWorkspace(
    BuildContext context,
    AppState state,
    Workspace workspace,
  ) async {
    try {
      await state.selectWorkspace(workspace.id);
      if (context.mounted) {
        showSnack(context, '已切换到工作空间「${workspace.name}」');
      }
    } catch (error) {
      if (context.mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _logout(BuildContext context, AppState state) async {
    final confirmed = await showConfirmDialog(
      context,
      title: '退出登录',
      message: '确认退出当前账号？退出后需要重新输入用户名和密码。',
      confirmLabel: '退出',
    );
    if (!confirmed || !context.mounted) {
      return;
    }
    try {
      await state.logout();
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
    final user = state.user;
    return SingleChildScrollView(
      padding: const EdgeInsets.all(16),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 760),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(18),
                  child: Row(
                    children: [
                      CircleAvatar(
                        radius: 30,
                        backgroundColor: scheme.primaryContainer,
                        child: Text(
                          _initial(user?.nickname ?? user?.username ?? '?'),
                          style: TextStyle(
                            fontSize: 22,
                            fontWeight: FontWeight.w700,
                            color: scheme.onPrimaryContainer,
                          ),
                        ),
                      ),
                      const SizedBox(width: 16),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              user?.nickname ?? '未登录',
                              style: Theme.of(context).textTheme.titleMedium?.copyWith(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              '@${user?.username ?? '-'}',
                              style: TextStyle(color: scheme.onSurfaceVariant),
                            ),
                            if (user?.email != null) ...[
                              const SizedBox(height: 2),
                              Text(
                                user!.email,
                                style: TextStyle(
                                  fontSize: 12,
                                  color: scheme.onSurfaceVariant,
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                      OutlinedButton.icon(
                        key: const Key('logout_button'),
                        onPressed: () => _logout(context, state),
                        icon: const Icon(Icons.logout, size: 18),
                        label: const Text('退出登录'),
                      ),
                    ],
                  ),
                ),
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  Text(
                    '工作空间',
                    style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(
                    '${state.workspaces.length}',
                    style: TextStyle(fontSize: 12, color: scheme.outline),
                  ),
                  const Spacer(),
                  FilledButton.tonalIcon(
                    key: const Key('new_workspace_button'),
                    onPressed: () => showCreateTeamWorkspaceDialog(context),
                    icon: const Icon(Icons.group_add_outlined, size: 18),
                    label: const Text('创建团队空间'),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Card(
                clipBehavior: Clip.antiAlias,
                child: state.workspaces.isEmpty
                    ? const Padding(
                        padding: EdgeInsets.all(16),
                        child: Text('暂无工作空间'),
                      )
                    : ListView.separated(
                        shrinkWrap: true,
                        physics: const NeverScrollableScrollPhysics(),
                        itemCount: state.workspaces.length,
                        separatorBuilder: (_, _) => const Divider(height: 1),
                        itemBuilder: (context, index) {
                          final workspace = state.workspaces[index];
                          final selected = workspace.id == state.selectedWorkspaceId;
                          return ListTile(
                            leading: Icon(
                              workspace.isPersonal
                                  ? Icons.person_outline
                                  : Icons.groups_outlined,
                              color: selected ? scheme.primary : null,
                            ),
                            title: Text(
                              workspace.name,
                              style: TextStyle(
                                fontWeight: selected
                                    ? FontWeight.w700
                                    : FontWeight.w500,
                              ),
                            ),
                            subtitle: Text(
                              '${workspace.isPersonal ? '个人空间' : '团队空间'} · '
                              '角色：${roleLabel(workspace.role)} · '
                              '${workspace.memberCount} 位成员',
                              style: const TextStyle(fontSize: 12),
                            ),
                            trailing: selected
                                ? Chip(
                                    avatar: Icon(
                                      Icons.check_circle,
                                      size: 16,
                                      color: scheme.primary,
                                    ),
                                    label: const Text('当前'),
                                  )
                                : TextButton(
                                    onPressed: () =>
                                        _selectWorkspace(context, state, workspace),
                                    child: const Text('切换'),
                                  ),
                            onTap: selected
                                ? null
                                : () => _selectWorkspace(context, state, workspace),
                          );
                        },
                      ),
              ),
              const SizedBox(height: 16),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        '关于',
                        style: Theme.of(context).textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        'GEOZONE 精域 · Flutter PC Web 用户端（与移动端共用工程）',
                        style: TextStyle(
                          fontSize: 12,
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                      const SizedBox(height: 4),
                      Text(
                        'API：${state.apiBaseUrl}',
                        style: TextStyle(
                          fontSize: 12,
                          color: scheme.onSurfaceVariant,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  String _initial(String text) {
    final trimmed = text.trim();
    return trimmed.isEmpty ? '?' : trimmed[0].toUpperCase();
  }
}
