# AGENTS.md — GEOZONE 开发规范（AI 与人类协作者必读）

> 本文件是项目开发规范的唯一入口。参与本项目的所有贡献者（含 AI 编程助手）在写代码前必须先读完本文件。  
> 文档体系：《GEOZONE_产品与技术方案整合文档.md》= 概要设计（真源）→ 《GEOZONE_详细设计.md》→ 《GEOZONE_接口文档.md》→ 本文件。冲突时以上游为准。

## 1. 项目一句话

GEOZONE：用户自定义优先的多层级空间地图与导航平台。Flutter 双端 + Python/FastAPI + PostGIS + Redis + RustFS（S3 兼容对象存储），Docker Compose 部署。

## 2. 技术栈版本锁定

| 层 | 锁定 |
|---|---|
| 后端 | Python 3.14 + FastAPI ≥0.115 + Pydantic v2 + SQLAlchemy 2.0 + GeoAlchemy2 + Alembic |
| 空间 | PostGIS 3.4（PG16 镜像 `postgis/postgis:16-3.4`）、shapely ≥2.0、pyproj ≥3.6 |
| 基础设施 | Redis 7.2、RustFS（S3 兼容对象存储）、Caddy 2 |
| 依赖管理 | `requirements.txt` 精确版本（`pip freeze` 产物）；**新增依赖必须先说明理由并经确认** |

## 3. 目录结构（与详细设计 4.1 一致，不得擅改）

```
geozone-backend/
├── app/
│   ├── main.py
│   ├── core/          # config/security/deps/logging/exceptions/redis
│   ├── api/           # 路由层：只做出入参声明与依赖注入
│   ├── models/        # SQLAlchemy ORM
│   ├── schemas/       # Pydantic 出入参
│   ├── services/      # 业务逻辑与事务边界
│   ├── repositories/  # 查询封装
│   ├── spatial/       # 坐标/几何/锚定
│   ├── navigation/    # 导航图
│   ├── utils/
│   └── tasks/         # 后台任务（按需）
├── migrations/        # Alembic
├── tests/
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── README.md
```

**依赖规则：** api → services → repositories → models；spatial/navigation 只被 services 调用。api 禁止 import repositories；services 禁止 import fastapi.Request。

## 4. 命名规范

- Python：snake_case；类 PascalCase；常量 UPPER_SNAKE。
- API：资源复数、kebab-case（`/object-types/{type_id}`），与接口文档一致。
- 数据库：表/列 snake_case、表名复数；索引 `idx_` / 唯一 `uq_`。
- 错误码：`UPPER_SNAKE`，新增必须同步接口文档附录 A。
- 分支：`feature/{issue}-{slug}`、`fix/{issue}-{slug}`。
- Commit：`type(scope): subject`（feat/fix/refactor/test/docs/chore，中文 subject 可）。

## 5. 数据库规范

1. **一切结构变更走 Alembic 迁移**，禁止手改生产库；迁移遵循 Expand-Contract（详细设计 3.5）。
2. 主键 UUIDv7 由应用层生成；时间列 `timestamptz` UTC；业务表带软删除 `deleted_at`；并发编辑表带 `version`。
3. 几何列 SRID 约定：室外 `4326`、室内本地 `0`（米制）；**任何 SQL 禁止跨 SRID 直接空间运算**；室内对象写 `local_geom` 真值 + 派生 `geom`。
4. 自定义属性 `custom_attributes` 的键必须经 `attribute_definitions` 校验，禁止未定义键直写。
5. 查询默认过滤 `deleted_at IS NULL`（repository 基类统一注入）。
6. 乐观锁分工：map_objects/regions/map_layers/floors 用各自 version 列；专业表（roads/buildings/spaces/doors/connectors）复用 map_objects.version。
7. 对象写事务必须同步插入 object_versions 快照行（版本恢复的数据基础）。
8. 自定义室内区域（设备区、消防分区等）必须走自定义 object_type + floor_id + local_geom 路径（接口 8.2），**禁止塞进 space_type 封闭枚举**；space_type 仅作导航基础空间分类的建议值。

## 6. API 规范

1. 路由的出入参一律 Pydantic schema；响应结构、错误码、分页信封以《接口文档》为契约，改契约先改文档。
2. 错误统一走 `core/exceptions.py` → `{code, message, request_id, details}`；禁止裸抛 `HTTPException`。
3. 每个受限端点必须挂 `require_permission(resource_type, level)` 依赖，**禁止在 service 里"补判"**。
4. 写接口支持 `Idempotency-Key`；对象更新必须校验 `expected_version`（乐观锁）。
5. 专业属性（road/building/space/door）经对象接口的 `professional` 子对象读写；connectors 走专门接口。
6. 日志：结构化 JSON + request_id；ERROR 以上必须带上下文；敏感字段（password/token/email）脱敏。

## 7. 安全规范（红线）

1. 密钥只从环境变量读（清单见详细设计 10.4）；**任何密钥/密码不得写入代码、配置文件、镜像、日志**。
2. 密码 Argon2id；JWT HS256；Refresh 轮换与重放检测逻辑不得绕过（详细设计 5.1）。
3. SQL 一律参数绑定/ORM 表达式；用户输入拼进空间函数前必须白名单校验。
4. 附件下载必须校验 ACL 后发短时效预签名 URL；禁止生成公共可长期访问的 URL。
5. Redis 不可用时锁/限流必须报错（503），禁止静默放行；鉴权降级仅允许"纯 JWT 校验"，不得自造其他降级路径。
6. 缓存 key 遵循 `gz:{env}:{slot}:{scope}:…` 规范；私有数据 scope 必须 `u:{user_id}`，公共/共享 `g:` 或 `pub:`（详细设计 6.1）。

## 8. 坐标规范

- **存储与接口一律 WGS84**；GCJ-02 仅存在于客户端展示层转换。
- 楼层本地坐标（米制）只在室内对象与楼层锚定中使用；锚定变更后必须触发 geom 派生刷新。
- 坐标转换函数集中在 `spatial/`，禁止在业务代码内散落实现。

## 9. 测试要求

1. 提交前本地必须通过：`ruff check . && mypy app && pytest`。
2. services/spatial/navigation 单测覆盖率 ≥80%；每个 API 至少 3 个用例（正常/权限拒绝/校验失败）。
3. 关键场景回归清单见详细设计第 9 章；动到认证、权限、乐观锁、缓存失效、状态机的代码必须补回归用例。
4. 数据库迁移在 CI 对空库与上一版库各跑一遍。

## 10. Git 与发布

1. PR 必须 CI 绿（lint + type + test + docker build）才能合并；禁止 `--no-verify`、禁止 force push main。
2. 发布顺序：merge → tag → 镜像 → `alembic upgrade head` → 滚动更新（详细设计 10.3）。
3. 破坏性变更（表结构不兼容、契约变更）必须先出迁移与回滚方案并征得确认。

## 11. 禁止事项（AI 协作特别约束）

- ❌ 未经确认引入新依赖、新框架、新中间件。
- ❌ 未经确认做大规模架构改动（拆微服务、换 ORM、改认证方案）。
- ❌ 绕过权限检查、跳过乐观锁、直接操作生产数据。
- ❌ 绕过迁移手改表结构；删库、`TRUNCATE`、`DROP` 属高风险操作，必须先确认。
- ❌ 各模块自行发明数据结构/错误格式/缓存 key 规范——一律以详细设计与本文档为准。
- ❌ 宣称"已完成/已验证"而无实际运行结果佐证；每项交付报告：改了什么 / 验证命令与结果 / 遗留风险。
