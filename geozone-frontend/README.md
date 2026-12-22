# GEOZONE 精域 · Flutter 客户端（PC Web 用户端 / 移动端共用工程）

按《GEOZONE_详细设计.md》10.5 实现的前端客户端。**首版优先交付 PC Web 用户端**（桌面浏览器宽屏形态），同一工程后续可直接打包 Android/iOS（`flutter create --platforms android,ios .`）。

## 当前阶段（第一阶段已完成）

| 功能 | 说明 | 对接接口 |
|---|---|---|
| 登录 / 注册 | 表单校验、错误提示、注册即登录、Token 持久化与 401 自动刷新（单飞锁） | 2.1 / 2.2 / 2.3 / 2.4 / 3.1 |
| 项目与空间 | 空间切换、项目切换、新建项目、创建团队空间、退出登录 | 4.1 / 4.2 / 4.9 / 4.10 |
| 地图页 | 自绘矢量地图（区域/点线面对象/导航折线）、平移缩放、点击选中、对象详情、搜索（含公开范围开关）、新建对象、收藏切换、设为导航起终点；**室外编辑器（点线面绘制、顶点编辑、撤销/恢复、删除）** | 8.1 / 8.2 / 8.3 / 8.4 / 8.5 / 11.1 / 13 |
| 收藏页 | 收藏列表、目标摘要、取消收藏、点击对象回到地图 | 13 |
| 导航页 | 起终点对象选择、步行/车辆、仅无障碍、路线规划结果（距离/分段/告警）、导航历史查询与删除 | 12.1 / 12.3 / 12.4 |
| 图层页 | 图层列表、默认可见开关（乐观锁 `expected_version`）、新建、删除（空图层校验） | 6.1 / 6.2 / 6.3 / 6.5 |
| 我的页 | 用户资料、工作空间列表与切换、创建团队空间、退出登录 | 3.1 / 4.9 / 4.10 |
| **室内二维地图编辑器**（M1~M6） | 地图页「室内地图」入口 / 建筑详情「进入室内编辑」→ 建筑列表与新建、楼层条（新建/编辑/删除、平面尺寸/层高）、自绘二维画布（本地米制坐标、网格/比例尺、平移缩放）、绘制空间、门（入口/开闭）、同层连接、跨层连接器（列表/新建/编辑/删除）、楼层锚定校准（控制点对/仿射 + 任务轮询）、选中空间单环顶点拖拽改边界、属性面板与错误提示；**楼层底图上传/校准/移除（P1）** | 9.1~9.6、10.1~10.7、8.4 / 8.5、4.6、14.1~14.3 |

**说明**

- 响应式布局：宽屏（≥840dp，PC Web）左侧导航栏 + 顶栏项目切换 + 地图画布 + 右侧对象/搜索面板；窄屏底部五项导航，同一套页面 Widget 复用。
- 地图画布为自绘（`CustomPaint` + `InteractiveViewer`），不接入第三方地图 SDK，不写入任何地图密钥；存储与接口坐标一律 WGS84。
- 首次在没有对象类型的项目里新建对象时，对话框可内联快速创建基础对象类型（点/线/面），随后按几何类别生成示例几何；已有类型时按类型 `geometry_kind` 生成。
- 移动端打包、室内二维地图编辑器、对象编辑/版本恢复、导入导出、权限与贡献审核等属于后续阶段，详见详细设计 10.5。

## 室外地图编辑器（第二阶段核心）

- 入口：地图页编辑工具栏（「绘制点 / 线 / 面」与「编辑」操作、撤销/恢复按钮），浏览模式下拖动平移/滚轮缩放/点击选中，与编辑模式互斥。
- 绘制：选择或快速创建项目对象类型（几何类型匹配）→ 点单击落点、线/面连续加点（线 ≥2 点、面 ≥3 点）→「完成」→ 命名保存（`POST /projects/{id}/objects`，WGS84 `geometry`）。
- 顶点编辑：选中对象详情「编辑几何」→ 拖动点/单线/单外环面的顶点手柄（松手自动 `PATCH /objects/{id}` 保存，乐观锁冲突提示）；编辑态禁用平移、保留缩放；点空白退出编辑。
- 撤销/恢复：针对顶点几何变更记录旧/新几何，撤销=PATCH 旧、恢复=PATCH 新（按最新版本）；删除对象（详情「删除」+ 确认）。
- 暂不支持：MultiPoint/MultiLineString/MultiPolygon/带洞面的顶点编辑（此类对象隐藏「编辑几何」）。

## 室内二维地图编辑器（M1~M6 已完成）

- 入口：地图页工具栏「室内地图」（打开建筑列表）或选中建筑对象后详情中的「进入室内编辑」。
- 工作流：新建建筑（可选经纬度点）→ 楼层条管理（`level_index`、`plane_size`、层高；至少 2 层后才能建连接器）→ 画布工具：
  - **选择**：点击命中门 > 连接器 > 空间；选中空间显示顶点手柄，拖动单环多边形顶点即可改边界（PATCH `local_geometry` + `expected_version`）；
  - **绘制空间**：点击加点（≥3 点）→「完成空间」→ 名称/`space_type`（room/corridor/shop/public_area 等）→ `POST /floors/{id}/spaces`；
  - **放置门**：点击落点 → 名称/入口/开启状态/两端空间 → `POST /floors/{id}/doors`；编辑走 `PATCH /objects/{id}`（`local_geometry` + `professional.door`）；
  - **连接空间**：依次点击两个空间 → 连接类型/开放开关 → `POST /floors/{id}/connections`；右侧列表可切换 `is_open` / 删除；
  - **锚定**：楼层条「锚定」→ 控制点对（≥2）或仿射 a~f → `PUT /floors/{id}/anchor` 返回任务 → 前端每 500ms 轮询 `/tasks/{id}` 至 `done/failed`（上限 60 次）→ 刷新楼层与对象并提示重算数量；
  - **连接器**：右侧「新建连接器」→ 类型（电梯/楼梯/扶梯/坡道）、勾选 ≥2 层、逐层填写 x/y 落点（默认平面中心）、方向/开放/无障碍/核验状态/访问限制 → 列表查询 `GET /buildings/{id}/connectors`，编辑/删除走 `PATCH /connectors/{id}` / `DELETE /objects/{id}`。
- 坐标：画布仅操作楼层本地米制坐标（x 向东、y 向北）；WGS84 由后端按 `floors.anchor` 派生，前端不改写。
- **自定义室内对象与区域（P1）**：工具栏「绘制点 / 线 / 区域」→ 选择或快速创建项目自定义对象类型（几何类型匹配）→ 点单击落点、线/面连续加点后「完成对象」→ 命名保存（走 `POST /projects/{id}/objects`，`floor_id + local_geometry`）；画布按类型绘制点/线/面（洋红），选中后编辑名称/描述、单环面/线顶点拖拽改边界、可删除；侧边栏「自定义对象」列表与详情。
- **楼层底图与校准（P1）**：楼层条「楼层底图」按钮 → 选择 JPG/PNG/WebP 图片（≤20MB）→ 预签名直传并绑定楼层（`PATCH /floors/{id}`，写入 `plane_size.base_map`）→ 对话框内按预览调整底图宽（米，比例）、高（可锁定宽高比联动）、旋转（逆时针°）、中心 X/Y（米）→ 保存校准；支持更换底图与移除底图（保留平面尺寸）。底图按当前楼层加载并绘制在网格下方（半透明叠加，未加载时虚线占位）。
- P1 暂未包含：MultiPolygon/带洞空间的顶点级编辑（自定义室内对象/区域绘制已支持）。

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
│   ├── core/                         # config、api_client、token_store、geo_utils、local_projection、formatters、theme
│   ├── models/                       # user/workspace/project/object_type/layer/region/map_object/indoor/search/navigation/favorite
│   ├── state/                        # app_state（全局）、map_edit_controller（室外编辑器）、indoor_editor_state（室内编辑器）
│   └── ui/                           # login_page、home_shell、map_tab、favorites_tab、navigation_tab、layers_tab、profile_tab、indoor_workbench_page
│       └── widgets/                  # map_canvas、indoor_canvas、indoor_dialogs、dialogs、status_widgets
├── test/                             # geo_utils、local_projection、models、api_client、indoor_editor_state、app_flow、app_flow_indoor、live_backend（可选联调）、fake_backend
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

测试共 52 个通过 + 1 个默认跳过（`live_backend_test`）。

**对象存储 CORS**：底图经浏览器直传/直读 RustFS 预签名 URL，需要 S3 监听器返回 CORS 头。本地 compose 覆盖编排已默认 `RUSTFS_CORS_ALLOWED_ORIGINS=*`；生产需在 `.env` 配置前端来源（逗号分隔，如 `https://app.example.com`）。如果浏览器提示跨域，可在提交栏执行 `curl -s -o /dev/null -D - -H 'Origin: http://localhost:8080' <预签名下载 URL> | grep -i access-control` 检查。

真实后端联调测试（默认跳过；需本地 API 在 `localhost:8000` 运行）：

```bash
flutter test test/live_backend_test.dart --dart-define=LIVE_API=true
```

CI 在 `.github/workflows/ci.yml` 的 `frontend` job 中执行 `flutter pub get → analyze → test → build web`（Flutter 3.50.4）；后端 CI 覆盖全部接口、迁移往返与测试。

## 常见问题

- **登录 401 后自动刷新**：`ApiClient` 在收到 401 时调用 `/auth/refresh` 轮换令牌并重试原请求一次；并发 401 共用同一次刷新（单飞锁），刷新失败清理本地令牌并回到登录页。
- **Redis/后端不可用**：客户端展示后端错误信封 `message`；`NETWORK_ERROR` 提示检查网络或后端服务。
- **登录态存储**：仅保存 access/refresh token 于 `SharedPreferences`，不保存密码。
