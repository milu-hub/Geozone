import 'package:shared_preferences/shared_preferences.dart';

/// 持久化的访问令牌对（不包含用户信息）。
class StoredTokens {
  const StoredTokens({required this.accessToken, required this.refreshToken});

  final String accessToken;
  final String refreshToken;
}

/// 令牌存储抽象：生产使用 SharedPreferences，测试注入内存实现。
abstract class TokenStore {
  Future<StoredTokens?> read();

  Future<void> write(StoredTokens tokens);

  Future<void> clear();
}

class SharedPreferencesTokenStore implements TokenStore {
  static const String _accessKey = 'geozone.access_token';
  static const String _refreshKey = 'geozone.refresh_token';

  @override
  Future<StoredTokens?> read() async {
    final prefs = await SharedPreferences.getInstance();
    final access = prefs.getString(_accessKey);
    final refresh = prefs.getString(_refreshKey);
    if (access == null || refresh == null || access.isEmpty || refresh.isEmpty) {
      return null;
    }
    return StoredTokens(accessToken: access, refreshToken: refresh);
  }

  @override
  Future<void> write(StoredTokens tokens) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_accessKey, tokens.accessToken);
    await prefs.setString(_refreshKey, tokens.refreshToken);
  }

  @override
  Future<void> clear() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_accessKey);
    await prefs.remove(_refreshKey);
  }
}

class MemoryTokenStore implements TokenStore {
  MemoryTokenStore({StoredTokens? initial}) : _tokens = initial;

  StoredTokens? _tokens;

  StoredTokens? get tokens => _tokens;

  @override
  Future<StoredTokens?> read() async => _tokens;

  @override
  Future<void> write(StoredTokens tokens) async {
    _tokens = tokens;
  }

  @override
  Future<void> clear() async {
    _tokens = null;
  }
}
