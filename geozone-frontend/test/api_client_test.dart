import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:geozone_frontend/core/api_client.dart';
import 'package:geozone_frontend/core/token_store.dart';

http.Response _json(Object body, {int status = 200}) {
  return http.Response.bytes(
    utf8.encode(jsonEncode(body)),
    status,
    headers: const {'content-type': 'application/json; charset=utf-8'},
  );
}

http.Response _error(int status, String code, String message, {Object? details}) {
  return _json({
    'code': code,
    'message': message,
    'request_id': 'req-1',
    'details': details,
  }, status: status);
}

Map<String, dynamic> _tokenBody({
  String access = 'access-new',
  String refresh = 'refresh-new',
}) {
  return {
    'access_token': access,
    'token_type': 'Bearer',
    'expires_in': 900,
    'refresh_token': refresh,
    'user': {'id': 'u1', 'username': 'demo', 'nickname': '演示', 'avatar_url': null},
  };
}

void main() {
  test('附带 Bearer 令牌并解析 JSON 响应', () async {
    late http.Request captured;
    final mock = MockClient((request) async {
      captured = request;
      return _json({'ok': true});
    });
    final store = MemoryTokenStore(
      initial: const StoredTokens(accessToken: 'access-1', refreshToken: 'refresh-1'),
    );
    final api = ApiClient(
      baseUrl: 'http://test.local/',
      httpClient: mock,
      tokenStore: store,
    );
    final result = await api.get('/api/v1/projects', query: {'page': '1'});
    expect(result, {'ok': true});
    expect(captured.url.toString(), 'http://test.local/api/v1/projects?page=1');
    expect(captured.headers['Authorization'], 'Bearer access-1');
    expect(captured.headers['Accept'], 'application/json');
  });

  test('POST 发送 JSON 请求体并解析 201', () async {
    late http.Request captured;
    final mock = MockClient((request) async {
      captured = request;
      return _json({'id': 'p1'}, status: 201);
    });
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: MemoryTokenStore(),
    );
    final result = await api.post(
      '/api/v1/auth/login',
      body: {'username_or_email': 'demo', 'password': 'Password123'},
      authenticated: false,
    );
    expect(result, {'id': 'p1'});
    expect(captured.headers['Content-Type'], 'application/json; charset=utf-8');
    expect(captured.headers.containsKey('Authorization'), isFalse);
    expect(jsonDecode(captured.body), {
      'username_or_email': 'demo',
      'password': 'Password123',
    });
  });

  test('错误响应映射为 ApiException 信封字段', () async {
    final mock = MockClient((request) async {
      return _error(
        409,
        'OBJECT_VERSION_CONFLICT',
        '对象已被他人修改',
        details: {'latest_version': 3},
      );
    });
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: MemoryTokenStore(),
    );
    await expectLater(
      api.get('/api/v1/objects/o1'),
      throwsA(
        isA<ApiException>()
            .having((error) => error.statusCode, 'statusCode', 409)
            .having((error) => error.code, 'code', 'OBJECT_VERSION_CONFLICT')
            .having((error) => error.message, 'message', '对象已被他人修改')
            .having((error) => error.requestId, 'requestId', 'req-1')
            .having((error) => error.details, 'details', {'latest_version': 3}),
      ),
    );
  });

  test('非 JSON 错误响应按 HTTP 状态兜底', () async {
    final mock = MockClient((request) async {
      return http.Response('Bad Gateway', 502);
    });
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: MemoryTokenStore(),
    );
    await expectLater(
      api.get('/api/v1/projects'),
      throwsA(
        isA<ApiException>()
            .having((error) => error.code, 'code', 'HTTP_502')
            .having((error) => error.statusCode, 'statusCode', 502),
      ),
    );
  });

  test('204 响应返回 null', () async {
    final mock = MockClient((request) async => http.Response('', 204));
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: MemoryTokenStore(
        initial: const StoredTokens(accessToken: 'a', refreshToken: 'r'),
      ),
    );
    expect(await api.delete('/api/v1/favorites/object/o1'), isNull);
  });

  test('401 时刷新令牌一次并重试原请求', () async {
    final store = MemoryTokenStore(
      initial: const StoredTokens(accessToken: 'access-old', refreshToken: 'refresh-old'),
    );
    var refreshCalls = 0;
    final mock = MockClient((request) async {
      if (request.url.path == '/api/v1/auth/refresh') {
        refreshCalls++;
        final body = jsonDecode(request.body) as Map<String, dynamic>;
        expect(body['refresh_token'], 'refresh-old');
        return _json(_tokenBody());
      }
      if (request.url.path == '/api/v1/projects') {
        if (request.headers['Authorization'] == 'Bearer access-new') {
          return _json({
            'items': <Object>[],
            'page': 1,
            'page_size': 20,
            'total': 0,
          });
        }
        return _error(401, 'TOKEN_EXPIRED', '访问令牌已过期');
      }
      return _error(404, 'NOT_FOUND', '未找到');
    });
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: store,
    );
    final result = await api.get('/api/v1/projects');
    expect(result['total'], 0);
    expect(refreshCalls, 1);
    expect(store.tokens?.accessToken, 'access-new');
    expect(store.tokens?.refreshToken, 'refresh-new');
  });

  test('并发 401 仅触发一次刷新（单飞锁）', () async {
    final store = MemoryTokenStore(
      initial: const StoredTokens(accessToken: 'access-old', refreshToken: 'refresh-old'),
    );
    var refreshCalls = 0;
    var resourceHits = 0;
    final mock = MockClient((request) async {
      if (request.url.path == '/api/v1/auth/refresh') {
        refreshCalls++;
        await Future<void>.delayed(const Duration(milliseconds: 30));
        return _json(_tokenBody());
      }
      resourceHits++;
      if (request.headers['Authorization'] == 'Bearer access-new') {
        return _json({'authorized': true});
      }
      return _error(401, 'TOKEN_EXPIRED', '访问令牌已过期');
    });
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: store,
    );
    final results = await Future.wait([
      api.get('/api/v1/a'),
      api.get('/api/v1/b'),
    ]);
    expect(results.every((item) => item['authorized'] == true), isTrue);
    expect(refreshCalls, 1);
    expect(resourceHits, 4); // 两次初始 401 + 两次携带新令牌重试
  });

  test('刷新失败清理令牌并触发会话失效回调', () async {
    final store = MemoryTokenStore(
      initial: const StoredTokens(accessToken: 'access-old', refreshToken: 'refresh-old'),
    );
    var expiredCalled = false;
    final mock = MockClient((request) async {
      if (request.url.path == '/api/v1/auth/refresh') {
        return _error(401, 'REFRESH_TOKEN_REUSED', '刷新令牌已重放');
      }
      return _error(401, 'TOKEN_EXPIRED', '访问令牌已过期');
    });
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: store,
    )..onSessionExpired = () => expiredCalled = true;
    await expectLater(
      api.get('/api/v1/projects'),
      throwsA(isA<ApiException>().having((error) => error.statusCode, 'statusCode', 401)),
    );
    expect(expiredCalled, isTrue);
    expect(store.tokens, isNull);
  });

  test('网络异常映射为 NETWORK_ERROR', () async {
    final mock = MockClient((request) async {
      throw http.ClientException('connection refused');
    });
    final api = ApiClient(
      baseUrl: 'http://test.local',
      httpClient: mock,
      tokenStore: MemoryTokenStore(),
    );
    await expectLater(
      api.get('/api/v1/projects'),
      throwsA(
        isA<ApiException>()
            .having((error) => error.code, 'code', 'NETWORK_ERROR')
            .having((error) => error.statusCode, 'statusCode', 0),
      ),
    );
  });

  test('friendlyError 将常见错误码转为中文提示', () {
    expect(
      friendlyError(
        const ApiException(statusCode: 409, code: 'OBJECT_VERSION_CONFLICT', message: 'x'),
      ),
      contains('已被他人修改'),
    );
    expect(
      friendlyError(
        const ApiException(statusCode: 429, code: 'RATE_LIMITED', message: 'x'),
      ),
      contains('频繁'),
    );
    expect(friendlyError(StateError('boom')), contains('操作失败'));
  });
}
