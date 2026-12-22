import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:http/http.dart' as http;

import 'package:geozone_frontend/core/token_store.dart';

/// 后端统一错误信封 `{code, message, request_id, details}` 的客户端映射。
class ApiException implements Exception {
  const ApiException({
    required this.statusCode,
    required this.code,
    required this.message,
    this.requestId,
    this.details,
  });

  final int statusCode;
  final String code;
  final String message;
  final String? requestId;
  final Object? details;

  factory ApiException.fromResponse(int statusCode, String body) {
    try {
      final decoded = jsonDecode(body);
      if (decoded is Map<String, dynamic>) {
        return ApiException(
          statusCode: statusCode,
          code: (decoded['code'] ?? 'HTTP_$statusCode').toString(),
          message: (decoded['message'] ?? '请求失败').toString(),
          requestId: decoded['request_id']?.toString(),
          details: decoded['details'],
        );
      }
    } on FormatException {
      // 非 JSON 响应按 HTTP 状态兜底
    }
    return ApiException(
      statusCode: statusCode,
      code: 'HTTP_$statusCode',
      message: '请求失败（HTTP $statusCode）',
    );
  }

  bool get isUnauthorized => statusCode == 401;

  @override
  String toString() => 'ApiException($statusCode, $code, $message)';
}

/// REST 客户端：Bearer 认证、错误信封解析、401 自动刷新（单飞锁）并重试一次。
class ApiClient {
  ApiClient({
    required this.baseUrl,
    http.Client? httpClient,
    TokenStore? tokenStore,
    this.onSessionExpired,
  }) : _http = httpClient ?? http.Client(),
       _tokenStore = tokenStore ?? MemoryTokenStore();

  final String baseUrl;
  final http.Client _http;
  final TokenStore _tokenStore;

  /// 会话失效（刷新失败/令牌被撤销）时回调，由 AppState 切回登录页。
  void Function()? onSessionExpired;

  StoredTokens? _cachedTokens;
  bool _tokensLoaded = false;
  Future<bool>? _refreshInFlight;

  String get _base {
    return baseUrl.endsWith('/')
        ? baseUrl.substring(0, baseUrl.length - 1)
        : baseUrl;
  }

  Future<StoredTokens?> _readTokens() async {
    if (!_tokensLoaded) {
      _cachedTokens = await _tokenStore.read();
      _tokensLoaded = true;
    }
    return _cachedTokens;
  }

  Future<StoredTokens?> currentTokens() => _readTokens();

  Future<void> setTokens(String accessToken, String refreshToken) async {
    final tokens = StoredTokens(
      accessToken: accessToken,
      refreshToken: refreshToken,
    );
    _cachedTokens = tokens;
    _tokensLoaded = true;
    await _tokenStore.write(tokens);
  }

  Future<void> clearTokens() async {
    _cachedTokens = null;
    _tokensLoaded = true;
    await _tokenStore.clear();
  }

  Future<dynamic> get(
    String path, {
    Map<String, String>? query,
    bool authenticated = true,
  }) {
    return request('GET', path, query: query, authenticated: authenticated);
  }

  Future<dynamic> post(
    String path, {
    Object? body,
    Map<String, String>? query,
    bool authenticated = true,
  }) {
    return request(
      'POST',
      path,
      body: body,
      query: query,
      authenticated: authenticated,
    );
  }

  Future<dynamic> patch(
    String path, {
    Object? body,
    Map<String, String>? query,
    bool authenticated = true,
  }) {
    return request(
      'PATCH',
      path,
      body: body,
      query: query,
      authenticated: authenticated,
    );
  }

  Future<dynamic> put(
    String path, {
    Object? body,
    Map<String, String>? query,
    bool authenticated = true,
  }) {
    return request(
      'PUT',
      path,
      body: body,
      query: query,
      authenticated: authenticated,
    );
  }

  Future<dynamic> delete(
    String path, {
    Object? body,
    Map<String, String>? query,
    bool authenticated = true,
  }) {
    return request(
      'DELETE',
      path,
      body: body,
      query: query,
      authenticated: authenticated,
    );
  }

  /// 直传预签名 URL（对象存储，不带 Bearer 认证头）。
  Future<void> uploadToPresignedUrl(
    String url,
    Uint8List bytes, {
    String? contentType,
  }) async {
    http.Response response;
    try {
      response = await _http.put(
        Uri.parse(url),
        headers: <String, String>{
          if (contentType != null && contentType.isNotEmpty)
            'Content-Type': contentType,
        },
        body: bytes,
      );
    } catch (_) {
      throw const ApiException(
        statusCode: 0,
        code: 'NETWORK_ERROR',
        message: '上传文件失败，请检查网络或对象存储服务',
      );
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw ApiException(
        statusCode: response.statusCode,
        code: 'UPLOAD_FAILED',
        message: '上传文件失败（HTTP ${response.statusCode}）',
      );
    }
  }

  /// 读取预签名下载 URL 或任意对象存储直链的字节。
  Future<Uint8List> fetchBytes(String url) async {
    http.Response response;
    try {
      response = await _http.get(Uri.parse(url));
    } catch (_) {
      throw const ApiException(
        statusCode: 0,
        code: 'NETWORK_ERROR',
        message: '读取文件失败，请检查网络或对象存储服务',
      );
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw ApiException(
        statusCode: response.statusCode,
        code: 'FILE_FETCH_FAILED',
        message: '读取文件失败（HTTP ${response.statusCode}）',
      );
    }
    return response.bodyBytes;
  }

  Future<dynamic> request(
    String method,
    String path, {
    Map<String, String>? query,
    Object? body,
    bool authenticated = true,
    Map<String, String>? headers,
    bool retryOnUnauthorized = true,
  }) async {
    http.Response response;
    try {
      response = await _send(
        method,
        path,
        query: query,
        body: body,
        authenticated: authenticated,
        headers: headers,
      );
    } catch (_) {
      throw const ApiException(
        statusCode: 0,
        code: 'NETWORK_ERROR',
        message: '无法连接服务器，请检查网络或后端服务',
      );
    }

    if (response.statusCode == 401 && authenticated && retryOnUnauthorized) {
      final refreshed = await _refreshTokens();
      if (refreshed) {
        try {
          response = await _send(
            method,
            path,
            query: query,
            body: body,
            authenticated: true,
            headers: headers,
          );
        } catch (_) {
          throw const ApiException(
            statusCode: 0,
            code: 'NETWORK_ERROR',
            message: '无法连接服务器，请检查网络或后端服务',
          );
        }
      }
    }
    return _decode(response);
  }

  Future<http.Response> _send(
    String method,
    String path, {
    Map<String, String>? query,
    Object? body,
    required bool authenticated,
    Map<String, String>? headers,
  }) async {
    final hasQuery = query != null && query.isNotEmpty;
    final uri = Uri.parse('$_base$path').replace(
      queryParameters: hasQuery ? query : null,
    );
    final request = http.Request(method, uri);
    request.headers['Accept'] = 'application/json';
    if (headers != null) {
      request.headers.addAll(headers);
    }
    if (body != null) {
      request.headers['Content-Type'] = 'application/json; charset=utf-8';
      request.body = jsonEncode(body);
    }
    if (authenticated) {
      final tokens = await _readTokens();
      if (tokens != null) {
        request.headers['Authorization'] = 'Bearer ${tokens.accessToken}';
      }
    }
    final streamed = await _http.send(request);
    return http.Response.fromStream(streamed);
  }

  dynamic _decode(http.Response response) {
    final bodyText = utf8.decode(response.bodyBytes);
    if (response.statusCode >= 200 && response.statusCode < 300) {
      if (response.statusCode == 204 || bodyText.trim().isEmpty) {
        return null;
      }
      return jsonDecode(bodyText);
    }
    throw ApiException.fromResponse(response.statusCode, bodyText);
  }

  Future<bool> _refreshTokens() {
    final inFlight = _refreshInFlight;
    if (inFlight != null) {
      return inFlight;
    }
    final future = _doRefresh();
    _refreshInFlight = future;
    future.whenComplete(() {
      if (identical(_refreshInFlight, future)) {
        _refreshInFlight = null;
      }
    });
    return future;
  }

  Future<bool> _doRefresh() async {
    final tokens = await _readTokens();
    if (tokens == null) {
      return false;
    }
    try {
      final response = await _send(
        'POST',
        '/api/v1/auth/refresh',
        body: {'refresh_token': tokens.refreshToken},
        authenticated: false,
      );
      if (response.statusCode >= 200 && response.statusCode < 300) {
        final data =
            jsonDecode(utf8.decode(response.bodyBytes)) as Map<String, dynamic>;
        await setTokens(
          data['access_token'] as String,
          data['refresh_token'] as String,
        );
        return true;
      }
    } catch (_) {
      // 刷新失败统一按会话失效处理
    }
    await clearTokens();
    onSessionExpired?.call();
    return false;
  }
}

/// 将异常转为界面可读文案。
String friendlyError(Object error) {
  if (error is ApiException) {
    switch (error.code) {
      case 'NETWORK_ERROR':
        return error.message;
      case 'OBJECT_VERSION_CONFLICT':
        return '数据已被他人修改，请刷新最新数据后重试';
      case 'LOCK_HELD_BY_OTHER':
        return '对象正被他人编辑，请稍后再试';
      case 'RATE_LIMITED':
        return '操作过于频繁，请稍后重试';
      case 'ACCOUNT_LOCKED':
        return '登录失败次数过多，账号已临时锁定';
      case 'INVALID_CREDENTIALS':
        return '用户名/邮箱或密码不正确';
      default:
        return error.message;
    }
  }
  return '操作失败：$error';
}
