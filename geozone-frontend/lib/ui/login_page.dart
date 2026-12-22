import 'package:material_ui/material_ui.dart';

import 'package:geozone_frontend/app.dart';
import 'package:geozone_frontend/core/api_client.dart';

final RegExp _usernamePattern = RegExp(r'^[a-zA-Z0-9_]{3,32}$');
final RegExp _emailPattern = RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$');

/// 登录 / 注册页（接口 2.1/2.2）。
class LoginPage extends StatefulWidget {
  const LoginPage({super.key, this.startupMessage});

  final String? startupMessage;

  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final GlobalKey<FormState> _formKey = GlobalKey<FormState>();
  final TextEditingController _identifierController = TextEditingController();
  final TextEditingController _loginPasswordController = TextEditingController();
  final TextEditingController _regUsernameController = TextEditingController();
  final TextEditingController _regNicknameController = TextEditingController();
  final TextEditingController _regEmailController = TextEditingController();
  final TextEditingController _regPasswordController = TextEditingController();

  bool _registerMode = false;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _identifierController.dispose();
    _loginPasswordController.dispose();
    _regUsernameController.dispose();
    _regNicknameController.dispose();
    _regEmailController.dispose();
    _regPasswordController.dispose();
    super.dispose();
  }

  void _toggleMode() {
    setState(() {
      _registerMode = !_registerMode;
      _error = null;
    });
  }

  Future<void> _submit() async {
    if (!(_formKey.currentState?.validate() ?? false)) {
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final state = AppScope.read(context);
    try {
      if (_registerMode) {
        await state.register(
          username: _regUsernameController.text.trim(),
          email: _regEmailController.text.trim(),
          password: _regPasswordController.text,
          nickname: _regNicknameController.text.trim(),
        );
      } else {
        await state.login(
          usernameOrEmail: _identifierController.text.trim(),
          password: _loginPasswordController.text,
        );
      }
    } catch (error) {
      if (mounted) {
        setState(() => _error = friendlyError(error));
      }
    } finally {
      if (mounted) {
        setState(() => _busy = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final wide = MediaQuery.sizeOf(context).width >= 900;
    final card = _buildFormCard(context);
    return Scaffold(
      body: DecoratedBox(
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [
              scheme.primaryContainer.withValues(alpha: 0.55),
              scheme.surfaceContainerLowest,
            ],
          ),
        ),
        child: SafeArea(
          child: Center(
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(24),
              child: wide
                  ? ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 1040),
                      child: Row(
                        children: [
                          Expanded(child: _buildBrand(context)),
                          const SizedBox(width: 48),
                          SizedBox(width: 440, child: card),
                        ],
                      ),
                    )
                  : ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 460),
                      child: card,
                    ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildBrand(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final textTheme = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            Icon(Icons.public, size: 44, color: scheme.primary),
            const SizedBox(width: 12),
            Text(
              'GEOZONE 精域',
              style: textTheme.headlineMedium?.copyWith(
                fontWeight: FontWeight.w800,
                color: scheme.primary,
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        Text(
          '用户自定义优先的多层级空间地图与导航平台',
          style: textTheme.titleMedium?.copyWith(color: scheme.onSurfaceVariant),
        ),
        const SizedBox(height: 28),
        _brandPoint(context, Icons.map_outlined, '多层级地图', '室外项目、建筑楼层到室内空间统一表达'),
        _brandPoint(context, Icons.edit_location_alt_outlined, '自定义对象与字段', '按需扩展对象类型、属性与图层样式'),
        _brandPoint(context, Icons.route_outlined, '室内外导航', '跨楼层连接器与道路网络一体化路径规划'),
        _brandPoint(context, Icons.groups_outlined, '协作与分享', '工作空间、细粒度 ACL 与公共贡献审核'),
      ],
    );
  }

  Widget _brandPoint(BuildContext context, IconData icon, String title, String subtitle) {
    final scheme = Theme.of(context).colorScheme;
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: scheme.primary, size: 22),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
                const SizedBox(height: 2),
                Text(subtitle, style: TextStyle(color: scheme.onSurfaceVariant, fontSize: 13)),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildFormCard(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Form(
          key: _formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                _registerMode ? '创建账号' : '登录 GEOZONE',
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                _registerMode
                    ? '注册后将自动创建个人工作空间并登录'
                    : '使用用户名或邮箱登录，继续你的地图项目',
                style: TextStyle(color: scheme.onSurfaceVariant, fontSize: 13),
              ),
              if (widget.startupMessage != null && _error == null) ...[
                const SizedBox(height: 12),
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: scheme.tertiaryContainer.withValues(alpha: 0.5),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(widget.startupMessage!, style: const TextStyle(fontSize: 12)),
                ),
              ],
              const SizedBox(height: 20),
              if (_registerMode) ..._buildRegisterFields() else ..._buildLoginFields(),
              if (_error != null) ...[
                const SizedBox(height: 12),
                Text(
                  _error!,
                  key: const Key('auth_error'),
                  style: TextStyle(color: scheme.error, fontSize: 13),
                ),
              ],
              const SizedBox(height: 20),
              FilledButton(
                key: const Key('auth_submit'),
                onPressed: _busy ? null : _submit,
                style: FilledButton.styleFrom(
                  padding: const EdgeInsets.symmetric(vertical: 14),
                ),
                child: _busy
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Text(_registerMode ? '注册并登录' : '登录'),
              ),
              const SizedBox(height: 8),
              TextButton(
                key: const Key('auth_toggle'),
                onPressed: _busy ? null : _toggleMode,
                child: Text(_registerMode ? '已有账号？返回登录' : '还没有账号？立即注册'),
              ),
            ],
          ),
        ),
      ),
    );
  }

  List<Widget> _buildLoginFields() {
    return [
      TextFormField(
        key: const Key('login_identifier'),
        controller: _identifierController,
        textInputAction: TextInputAction.next,
        autofillHints: const [AutofillHints.username],
        decoration: const InputDecoration(
          labelText: '用户名或邮箱',
          prefixIcon: Icon(Icons.person_outline),
        ),
        validator: (value) =>
            (value == null || value.trim().isEmpty) ? '请输入用户名或邮箱' : null,
      ),
      const SizedBox(height: 12),
      TextFormField(
        key: const Key('login_password'),
        controller: _loginPasswordController,
        obscureText: true,
        textInputAction: TextInputAction.done,
        onFieldSubmitted: (_) => _busy ? null : _submit(),
        decoration: const InputDecoration(
          labelText: '密码',
          prefixIcon: Icon(Icons.lock_outline),
        ),
        validator: (value) =>
            (value == null || value.isEmpty) ? '请输入密码' : null,
      ),
    ];
  }

  List<Widget> _buildRegisterFields() {
    return [
      TextFormField(
        key: const Key('register_username'),
        controller: _regUsernameController,
        decoration: const InputDecoration(
          labelText: '用户名',
          helperText: '3-32 位字母、数字或下划线',
          prefixIcon: Icon(Icons.badge_outlined),
        ),
        validator: (value) {
          final text = value?.trim() ?? '';
          if (!_usernamePattern.hasMatch(text)) {
            return '用户名需为 3-32 位字母、数字或下划线';
          }
          return null;
        },
      ),
      const SizedBox(height: 12),
      TextFormField(
        key: const Key('register_nickname'),
        controller: _regNicknameController,
        decoration: const InputDecoration(
          labelText: '昵称',
          prefixIcon: Icon(Icons.face_outlined),
        ),
        validator: (value) =>
            (value == null || value.trim().isEmpty) ? '请输入昵称' : null,
      ),
      const SizedBox(height: 12),
      TextFormField(
        key: const Key('register_email'),
        controller: _regEmailController,
        keyboardType: TextInputType.emailAddress,
        decoration: const InputDecoration(
          labelText: '邮箱',
          prefixIcon: Icon(Icons.mail_outline),
        ),
        validator: (value) {
          final text = value?.trim() ?? '';
          if (!_emailPattern.hasMatch(text)) {
            return '请输入正确的邮箱地址';
          }
          return null;
        },
      ),
      const SizedBox(height: 12),
      TextFormField(
        key: const Key('register_password'),
        controller: _regPasswordController,
        obscureText: true,
        decoration: const InputDecoration(
          labelText: '密码',
          helperText: '至少 8 位，包含字母和数字',
          prefixIcon: Icon(Icons.lock_outline),
        ),
        validator: (value) {
          final text = value ?? '';
          final hasLetter = RegExp(r'[A-Za-z]').hasMatch(text);
          final hasDigit = RegExp(r'\d').hasMatch(text);
          if (text.length < 8 || !hasLetter || !hasDigit) {
            return '密码至少 8 位且包含字母和数字';
          }
          return null;
        },
      ),
    ];
  }
}
