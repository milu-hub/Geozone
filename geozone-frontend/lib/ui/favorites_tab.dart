import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/formatters.dart';
import 'package:geozone_frontend/models/favorite.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/widgets/status_widgets.dart';

/// 收藏页（接口 13）：对象/路线/区域收藏列表、目标摘要、取消收藏。
class FavoritesTab extends StatelessWidget {
  const FavoritesTab({super.key, required this.onOpenObject});

  final ValueChanged<String> onOpenObject;

  Future<void> _refresh(BuildContext context, AppState state) async {
    try {
      await state.reloadFavorites();
    } catch (error) {
      if (context.mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  Future<void> _remove(
    BuildContext context,
    AppState state,
    FavoriteItem item,
  ) async {
    try {
      await state.removeFavorite(item);
      if (context.mounted) {
        showSnack(context, '已取消收藏');
      }
    } catch (error) {
      if (context.mounted) {
        showSnack(context, friendlyError(error), error: true);
      }
    }
  }

  IconData _typeIcon(String type) {
    switch (type) {
      case 'route':
        return Icons.route;
      case 'region':
        return Icons.crop_square;
      case 'object':
      default:
        return Icons.place_outlined;
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = AppScope.of(context);
    final scheme = Theme.of(context).colorScheme;
    final favorites = state.favorites;
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              Text(
                '我的收藏',
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(width: 8),
              Text(
                '${favorites.length}',
                style: TextStyle(fontSize: 12, color: scheme.outline),
              ),
              const Spacer(),
              IconButton(
                tooltip: '刷新收藏',
                onPressed: () => _refresh(context, state),
                icon: const Icon(Icons.refresh),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Expanded(
            child: favorites.isEmpty
                ? const EmptyState(
                    icon: Icons.star_border,
                    title: '还没有收藏',
                    subtitle: '在地图对象详情中点击「收藏」，方便快速找回常用地点',
                  )
                : Card(
                    clipBehavior: Clip.antiAlias,
                    child: ListView.separated(
                      itemCount: favorites.length,
                      separatorBuilder: (_, _) => const Divider(height: 1),
                      itemBuilder: (context, index) {
                        final item = favorites[index];
                        final summaryName = item.summaryName;
                        final accessible = item.summary != null;
                        return ListTile(
                          leading: CircleAvatar(
                            radius: 18,
                            backgroundColor: scheme.primaryContainer,
                            child: Icon(
                              _typeIcon(item.targetType),
                              size: 18,
                              color: scheme.onPrimaryContainer,
                            ),
                          ),
                          title: Text(
                            summaryName ?? '目标已删除或无权访问',
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              fontWeight: FontWeight.w600,
                              color: accessible
                                  ? null
                                  : scheme.onSurfaceVariant,
                            ),
                          ),
                          subtitle: Text(
                            '${favoriteTypeLabel(item.targetType)} · ${formatDateTime(item.createdAt)}',
                            style: const TextStyle(fontSize: 12),
                          ),
                          onTap: item.targetType == 'object' && accessible
                              ? () => onOpenObject(item.targetId)
                              : null,
                          trailing: IconButton(
                            tooltip: '取消收藏',
                            icon: const Icon(Icons.star, color: Color(0xFFF9A825)),
                            onPressed: () => _remove(context, state, item),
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
