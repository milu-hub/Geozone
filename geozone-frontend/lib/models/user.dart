import 'package:geozone_frontend/models/json_utils.dart';

/// 登录/注册/刷新响应中的用户摘要。
class UserBrief {
  const UserBrief({
    required this.id,
    required this.username,
    required this.nickname,
    this.avatarUrl,
  });

  final String id;
  final String username;
  final String nickname;
  final String? avatarUrl;

  factory UserBrief.fromJson(Map<String, dynamic> json) {
    return UserBrief(
      id: asString(json['id']),
      username: asString(json['username']),
      nickname: asString(json['nickname']),
      avatarUrl: asStringOrNull(json['avatar_url']),
    );
  }
}

/// GET /users/me 完整用户信息。
class UserMe {
  const UserMe({
    required this.id,
    required this.username,
    required this.email,
    required this.nickname,
    this.avatarUrl,
    this.createdAt,
  });

  final String id;
  final String username;
  final String email;
  final String nickname;
  final String? avatarUrl;
  final DateTime? createdAt;

  factory UserMe.fromJson(Map<String, dynamic> json) {
    return UserMe(
      id: asString(json['id']),
      username: asString(json['username']),
      email: asString(json['email']),
      nickname: asString(json['nickname']),
      avatarUrl: asStringOrNull(json['avatar_url']),
      createdAt: parseDateTime(json['created_at']),
    );
  }
}

/// 认证响应（登录/注册/刷新）。
class TokenBundle {
  const TokenBundle({
    required this.accessToken,
    required this.tokenType,
    required this.expiresIn,
    required this.refreshToken,
    required this.user,
  });

  final String accessToken;
  final String tokenType;
  final int expiresIn;
  final String refreshToken;
  final UserBrief user;

  factory TokenBundle.fromJson(Map<String, dynamic> json) {
    return TokenBundle(
      accessToken: asString(json['access_token']),
      tokenType: asString(json['token_type'], fallback: 'Bearer'),
      expiresIn: asInt(json['expires_in'], fallback: 900),
      refreshToken: asString(json['refresh_token']),
      user: UserBrief.fromJson(asMap(json['user'])),
    );
  }
}
