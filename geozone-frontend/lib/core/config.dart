/// 应用级配置（详细设计 10.5）。
class AppConfig {
  const AppConfig._();

  /// 后端 API 基地址，可通过 `--dart-define=API_BASE_URL=...` 注入。
  static const String apiBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'http://localhost:8000',
  );

  static const String apiPrefix = '/api/v1';
  static const String appName = 'GEOZONE 精域';
}
