import 'package:flutter/widgets.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/config.dart';
import 'package:geozone_frontend/core/token_store.dart';
import 'package:geozone_frontend/state/app_state.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  final api = ApiClient(
    baseUrl: AppConfig.apiBaseUrl,
    tokenStore: SharedPreferencesTokenStore(),
  );
  final state = AppState(api: api);
  runApp(GeozoneApp(state: state));
}
