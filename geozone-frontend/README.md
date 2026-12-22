# GEOZONE 精域 · Flutter 客户端（PC Web 用户端 / 移动端共用工程）

按《GEOZONE_详细设计.md》10.5 实现的前端客户端。**首版优先交付 PC Web 用户端**（桌面浏览器宽屏形态），同一工程后续可直接打包 Android/iOS（`flutter create --platforms android,ios .`）。

## 当前阶段（第一阶段已完成）

| 功能 | 说明 | 对接接口 |
|---|---|---|
| 登录 / 注册 | 表单校验、错误提示、注册即登录、Token 持久化与 401 自动刷新（单飞锁） | 2.1 / 2.2 / 2.3 / 2.4 / 3.1 |
| 项目与空间 | 空间切换、项目切换、新建项目、创建团队空间、退出登录 | 4.1 / 4.2 / 4.9 / 4.10 |
| 地图页 | 自绘矢量地图（区域/点线面对象/导航折线）、平移缩放、点击选中、对象详情、搜索（含公开范围开关）、新建对象、收藏切换、设为导航起终点 | 8.1 / 8.2 / 8.3 / 11.1 / 13 |
| 收藏页 | 收藏列表、目标摘要、取消收藏、点击对象回到地图 | 13 |
| 导航页 | 起终点对象选择、步行/车辆、仅无障碍、路线规划结果（距离/分段/告警）、导航历史查询与删除 | 12.1 / 12.3 / 12.4 |
| 图层页 | 图层列表、默认可见开关（乐观锁 `expected_version`）、新建、删除（空图层校验） | 6.1 / 6.2 / 6.3 / 6.5 |
| 我的页 | 用户资料、工作空间列表与切换、创建团队空间、退出登录 | 3.1 / 4.9 / 4.10 |

**说明**

- 响应式布局：宽屏（≥840dp，PC Web）左侧导航栏 + 顶栏项目切换 + 地图画布 + 右侧对象/搜索面板；窄屏底部五项导航，同一套页面 Widget 复用。
- 地图画布为自绘（`CustomPaint` + `InteractiveViewer`），不接入第三方地图 SDK，不写入任何地图密钥；存储与接口坐标一律 WGS84。
- 首次在没有对象类型的项目里新建对象时，对话框可内联快速创建基础对象类型（点/线/面），随后按几何类别生成示例几何；已有类型时按类型 `geometry_kind` 生成。
- 移动端打包、室内二维地图编辑器、对象编辑/版本恢复、导入导出、权限与贡献审核等属于后续阶段，详见详细设计 10.5。

## 技术基线

- Flutter `3.50.4` / Dart `3.14.4`（`environment: sdk: ^3.14.4`）
- 依赖：`http`（REST）、`shared_preferences`（Token 持久化）、`material_ui`（Flutter 3.50 拆分的 Material 组件库，由 `flutter create` 模板生成，属 Flutter 官方组件而非第三方状态/地图框架）
- 状态管理：`ChangeNotifier` + `InheritedNotifier`（`AppScope`），无额外路由/状态框架
- API 基地址：`--dart-define=API_BASE_URL=...`，默认 `http://localhost:8000`

## 目录结构

```
geozone-frontend/
├── lib/
│   ├── main.dart / app.dart          # 入口、MaterialApp、AppScope、根路由（启动/登录/主壳）
│   ├── core/                         # config、api_client、token_store、geo_utils、formatters、theme
│   ├── models/                       # user/workspace/project/object_type/layer/region/map_object/search/navigation/favorite
│   ├── state/app_state.dart          # 全局状态与接口编排
│   └── ui/                           # login_page、home_shell、map_tab、favorites_tab、navigation_tab、layers_tab、profile_tab
│       └── widgets/                  # map_canvas、dialogs、status_widgets
├── test/                             # geo_utils、models、api_client、app_flow（Widget）、live_backend（可选联调）
└── web/                              # Flutter Web 入口
```

## 本地运行

先启动后端（见 `geozone-backend/README.md`，dev 环境 CORS 默认放开 `*`）：

```bash
# 可选：创建演示账号与数据（密码通过环境变量提供，不写入代码）
DEMO_PASSWORD='Password123' geozone-backend/.venv/Scripts/python.exe geozone-backend/scripts/seed_demo.py

cd geozone-frontend
export PUB_HOSTED_URL=https://pub.flutter-io.cn
flutter pub get
flutter run -d chrome --dart-define=API_BASE_URL=http://localhost:8000
```

也可以构建后由任意静态服务器预览：

```bash
flutter build web --release --dart-define=API_BASE_URL=http://localhost:8000
python -m http.server 8080 --directory build/web
# 浏览器打开 http://localhost:8080
```

生产环境建议与后端同域由 Caddy 反代（或配置后端 `CORS_ORIGINS` 白名单），并通过 HTTPS 提供。

## 质量门禁

```bash
flutter analyze
flutter test
flutter build web --release
```

真实后端联调测试（默认跳过；需本地 API 在 `localhost:8000` 运行）：

```bash
flutter test test/live_backend_test.dart --dart-define=LIVE_API=true
```

CI 在 `.github/workflows/ci.yml` 的 `frontend` job 中执行 `flutter pub get → analyze → test → build web`（Flutter 3.50.4）。

## 常见问题

- **登录 401 后自动刷新**：`ApiClient` 在收到 401 时调用 `/auth/refresh` 轮换令牌并重试原请求一次；并发 401 共用同一次刷新（单飞锁），刷新失败清理本地令牌并回到登录页。
- **Redis/后端不可用**：客户端展示后端错误信封 `message`；`NETWORK_ERROR` 提示检查网络或后端服务。
- **登录态存储**：仅保存 access/refresh token 于 `SharedPreferences`，不保存密码。
