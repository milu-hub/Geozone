import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/core/theme.dart';
import 'package:geozone_frontend/state/app_state.dart';
import 'package:geozone_frontend/ui/home_shell.dart';
import 'package:geozone_frontend/ui/login_page.dart';

/// 向下提供 AppState（InheritedNotifier：notifyListeners 时自动重建依赖方）。
class AppScope extends InheritedNotifier<AppState> {
  const AppScope({
    super.key,
    required AppState super.notifier,
    required super.child,
  });

  static AppState of(BuildContext context) {
    final scope = context.dependOnInheritedWidgetOfExactType<AppScope>();
    assert(scope != null, 'AppScope 未挂载到组件树');
    return scope!.notifier!;
  }

  static AppState read(BuildContext context) {
    final scope = context.getInheritedWidgetOfExactType<AppScope>();
    assert(scope != null, 'AppScope 未挂载到组件树');
    return scope!.notifier!;
  }
}

class GeozoneApp extends StatefulWidget {
  const GeozoneApp({super.key, required this.state});

  final AppState state;

  @override
  State<GeozoneApp> createState() => _GeozoneAppState();
}

class _GeozoneAppState extends State<GeozoneApp> {
  @override
  void initState() {
    super.initState();
    if (widget.state.status == AppStatus.bootstrapping &&
        widget.state.user == null) {
      // 测试可直接注入已就绪的 AppState；仅在初始未启动时触发 bootstrap
      widget.state.bootstrap();
    }
  }

  @override
  Widget build(BuildContext context) {
    return AppScope(
      notifier: widget.state,
      child: MaterialApp(
        title: 'GEOZONE 精域',
        debugShowCheckedModeBanner: false,
        theme: buildAppTheme(),
        home: const _RootGate(),
      ),
    );
  }
}

class _RootGate extends StatelessWidget {
  const _RootGate();

  @override
  Widget build(BuildContext context) {
    final state = AppScope.of(context);
    switch (state.status) {
      case AppStatus.bootstrapping:
        return const _SplashScreen();
      case AppStatus.unauthenticated:
        return LoginPage(startupMessage: state.startupMessage);
      case AppStatus.authenticated:
        return const HomeShell();
    }
  }
}

class _SplashScreen extends StatelessWidget {
  const _SplashScreen();

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Scaffold(
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.public, size: 56, color: scheme.primary),
            const SizedBox(height: 16),
            Text('GEOZONE 精域', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 24),
            const SizedBox(
              width: 24,
              height: 24,
              child: CircularProgressIndicator(strokeWidth: 2.5),
            ),
          ],
        ),
      ),
    );
  }
}
