# GEOZONE 后端测试报告

| 项目 | 内容 |
|---|---|
| 测试对象 | GEOZONE 后端（`geozone-backend`，FastAPI + PostgreSQL/PostGIS + Redis + RustFS） |
| 代码版本 | `main` 分支，提交 `4f18471`（工作区干净） |
| 测试日期 | 2026-12-22 |
| 测试环境 | Python 3.14.7、PostgreSQL 16 + PostGIS 3.4、Redis 7.2、RustFS（S3 兼容），本地 Docker Compose 五服务均为 healthy |
| 测试范围 | 后端全部 18 组接口、业务服务、空间/导航算法、数据模型与缓存失效链路 |
| 结论 | **通过**：本地 `ruff`、`mypy`、`pytest` 全部通过；GitHub Actions 远程 CI 通过 |

---

## 1. 测试结果总览

| 检查项 | 命令 / 入口 | 结果 |
|---|---|---|
| 代码规范 | `ruff check .` | 通过（All checks passed） |
| 静态类型检查 | `mypy app` | 通过（116 个源文件 0 错误） |
| 自动化测试 | `pytest` | **110 passed / 110**，耗时 35.98s（覆盖率运行 50.02s） |
| 代码覆盖率 | `pytest --cov=app --cov-report=term` | 总覆盖率 **90%**（8346 语句，829 未覆盖） |
| 远端 CI | GitHub Actions `CI`，run `50984926678` | **completed / success** |
| 迁移验证 | `alembic upgrade/downgrade/upgrade` | 通过；head `b7e4c2a91f03`，30 张 public 表 |
| 数据一致性 | 测试后全表扫描 | 业务表 0 残留；仅 `alembic_version=1`、`object_types=5`（平台种子）、`spatial_ref_sys=8500`（PostGIS 内置） |

远端 CI 记录：
`https://github.com/milu-hub/Geozone/actions/runs/50984926678`

CI 实际执行的步骤均成功：初始化 PostgreSQL/Redis 容器 → 启动 RustFS → 安装依赖 → `ruff` → `mypy` → 空库 `alembic upgrade head` → 最新迁移 `downgrade -1` → `upgrade head` → 初始化对象存储桶 → `pytest`（110 passed）→ `docker build` api 镜像。

---

## 2. 测试策略与覆盖范围

- **接口集成测试**：FastAPI `TestClient` + httpx ASGI，直连真实 PostgreSQL/PostGIS、Redis、RustFS（非 mock）；覆盖正常流程、权限拒绝（401/403）、参数校验失败（422）、资源不存在（404）、状态/版本冲突（409）。
- **单元测试**：导航图算法（Dijkstra、道路吸附）、空间坐标/锚定换算、安全工具（JWT/密码哈希）、Redis key 拼接规范、Pydantic schema、模型 CHECK 约束、鉴权/限流依赖。
- **隔离与清理**：测试辅助类 `tests/support.py` 自动生成唯一账号；每个用例结束后清理数据库行、RustFS 测试对象、Redis 测试 key，保证可重复执行。
- **缓存失效专项**：验证对象详情、项目分块、权限结果、室内导航图缓存命中与写后失效。

### 覆盖率概况

| 分层 | 覆盖率 |
|---|---|
| 全量 `app/` | **90%** |
| `app/api/` 路由层 | 96% |
| `app/core/` 核心层（配置/认证/限流/Redis/存储/异常） | 94% |
| `app/services/ + app/spatial/ + app/navigation/`（设计目标 ≥80%） | **86%** |
| `app/services/` | 85% |
| `app/spatial/ + app/navigation/` | 90% |

单个模块中覆盖率较低、可作为后续补测重点：`services/platform_types.py` 42%、`services/avatar.py` 58%、`services/professional.py` 70%、`services/sync.py` 71%。

---

## 3. 用例分布（共 25 个测试文件 / 110 个用例）

### 3.1 接口集成测试（`tests/test_api_*.py`，15 个文件 / 48 个用例）

| 测试文件 | 用例数 | 覆盖接口与验证点 |
|---|---:|---|
| `test_api_auth.py` | 8 | 注册、登录、刷新令牌轮换/重放检测、登出、失败锁定、限流 |
| `test_api_users.py` | 2 | 当前用户信息、资料/头像 |
| `test_api_workspaces.py` | 2 | 工作空间列表/创建、团队空间成员管理 |
| `test_api_projects.py` | 4 | 项目 CRUD、发布版本、版本回滚、模板 |
| `test_api_regions_layers.py` | 3 | 区域树与几何校验、图层乐观锁与重排 |
| `test_api_object_types_templates.py` | 3 | 对象类型/字段定义、schema 版本、模板保存复用、平台类型保护 |
| `test_api_objects.py` | 5 | 对象 CRUD、bbox 分块与 ETag、属性校验、版本历史恢复、编辑锁、离线同步批量 |
| `test_api_indoor.py` | 6 | 建筑、楼层与锚定、空间、门、同层连接、跨层连接器、引用完整性守卫 |
| `test_api_search.py` | 2 | 关键词、scope（mine/workspace/public）、类型、bbox、自定义字段过滤 |
| `test_api_navigation.py` | 3 | 室内跨层、室外路网/单双行/无障碍/入口吸附、手绘路线、导航历史 |
| `test_api_favorites.py` | 1 | 收藏幂等创建、分页、摘要、权限与目标删除降级 |
| `test_api_attachments.py` | 2 | 真实 RustFS 预签名上传/确认/下载、MIME 白名单、20MB 限制、ACL 校验 |
| `test_api_importexport.py` | 3 | GeoJSON/GPX 导出、导入重映射（类型/楼层/空间/门/连接器）、异步任务隔离 |
| `test_api_permissions.py` | 2 | project/region/layer/object 多态 ACL 授权、重复授权、撤销、manage 追溯 |
| `test_api_contributions.py` | 2 | 贡献状态机、add/modify/fix 审核发布、驳回、非法状态迁移 |

### 3.2 专项与单元测试（10 个文件 / 62 个用例）

| 测试文件 | 用例数 | 覆盖内容 |
|---|---:|---|
| `test_cache_invalidation.py` | 3 | 对象详情缓存、项目分块缓存、权限缓存、导航图缓存的写入与失效 |
| `test_navigation_graph.py` | 6 | 导航图构建、Dijkstra 最短路、道路吸附/拆边等算法 |
| `test_platform_seed.py` | 1 | 5 个平台预置对象类型种子幂等 |
| `test_system.py` | 5 | `/healthz`、`/readyz`、`/version` |
| `test_deps.py` | 15 | Bearer 鉴权、限流、滑动窗口、依赖工厂 |
| `test_security.py` | 7 | JWT、密码策略/哈希、Refresh Token 安全 |
| `test_spatial.py` | 5 | 坐标转换、几何解析/输出、锚定仿射 |
| `test_schemas.py` | 11 | 请求/响应模型校验规则 |
| `test_models.py` | 5 | 枚举 CHECK 约束、列宽与枚举值匹配 |
| `test_redis_keys.py` | 4 | Redis key 命名规范与 TTL 常量 |

---

## 4. 详细设计第 9 章关键场景验证

| 必测关键场景 | 验证用例 | 结果 |
|---|---|---|
| 认证轮换与重放 | `test_api_auth.py`、`test_security.py` | 通过 |
| 乐观锁冲突 | `test_api_objects.py`、`test_api_regions_layers.py`、`test_api_objects` 更新冲突 | 通过 |
| 离线批量同步冲突行 | `test_api_objects.py` 同步批量用例 | 通过 |
| 权限回溯（对象无 ACL 走项目/工作空间） | `test_api_permissions.py`、`test_api_objects.py` | 通过 |
| 缓存失效正确性 | `test_cache_invalidation.py`、`test_api_permissions.py` | 通过 |
| 贡献状态机非法迁移（submitted→published 需审核） | `test_api_contributions.py` | 通过 |
| 楼层锚定变更后 geom 派生一致 | `test_api_indoor.py` 锚定重算用例 | 通过 |
| bbox 分块不重不漏 | `test_api_objects.py` 分块下发用例 | 通过 |
| 迁移可升级/可回退 | 本地与 CI 的 downgrade/upgrade 往返 + `test_models.py` 列宽防回归 | 通过 |

---

## 5. 测试期间发现并修复的问题

| 问题 | 处理结果 |
|---|---|
| `roads/connectors.verified_status` 列宽 `varchar(16)` 放不下枚举值 `platform_verified`（17 字符），写入会 500 | 新增迁移 `b7e4c2a91f03` 拓宽为 `varchar(32)`；同步模型；新增防回归单测 `test_enum_varchar_columns_fit_longest_value` |
| 容器内调用对象存储预签名地址失败（访问 `S3_PUBLIC_ENDPOINT` 查 bucket region） | 固定签名 `region=us-east-1` 本地签名，修复附件/头像预签名；补充真实 RustFS 附件全流程测试 |
| 测试清理阶段 `contributions/reviews` 外键阻塞用户/项目删除 | 调整测试清理顺序（先删审核/贡献，再删项目与用户） |
| 引入缓存后可能导致权限/详情陈旧 | 新增 `cache_invalidation.py` 统一失效链路，并补充缓存失效集成测试 |

---

## 6. 遗留风险与未覆盖范围

1. **前端未开发**：当前仓库只有后端与设计文档，Flutter 双端尚未创建；本轮无 UI 自动化/E2E 测试。
2. **性能与压力测试未执行**：详细设计的 P95 指标（对象分块 ≤300ms、搜索 ≤500ms、路径规划 ≤1s）与并发容量尚未压测，仅完成功能与正确性验证。
3. **部分模块单测覆盖率低于 80%**：虽 `services/spatial/navigation` 汇总 86% 达到 ≥80% 要求，但 `platform_types.py`（42%）、`avatar.py`（58%）、`professional.py`（70%）、`sync.py`（71%）可继续补测。
4. **环境差异**：本地为 Windows Git Bash + Docker Compose；CI 为 Ubuntu runner，均已通过；尚未覆盖真实生产 TLS、Caddy 域名代理与多副本滚动发布演练。
5. **运维配置项**：`REVIEWER_USERNAMES` 默认空，审核员账号需在环境变量中配置；每日备份 cron 需在宿主机安装；季度恢复演练仍为人工流程。
6. **依赖真实外部服务**：集成测试依赖运行中的 PostgreSQL/Redis/RustFS；本地未启动依赖时相关用例会被跳过（CI 中会启动服务容器）。

---

## 7. 复现方式

```bash
cd geozone-backend

# 全量质量门禁
ruff check .
mypy app
pytest

# 带覆盖率
pytest --cov=app --cov-report=term

# 迁移（本地需 .env 配置好数据库）
alembic current
alembic upgrade head
```

本地依赖可用 `docker compose up -d db redis storage` 启动（或完整 `docker compose up -d --build` 启动五服务）。

---

**报告结论：** 后端全部 18 组接口、迁移脚本与关键非功能链路（鉴权、权限、缓存失效、备份脚本）已通过本地与远程 CI 验证，测试 110/110 通过、覆盖率 90%，具备进入后端演示与前后端联调的条件；前端与性能测试列为下一阶段工作。
