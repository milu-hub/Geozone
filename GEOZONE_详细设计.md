# GEOZONE（精域）详细设计文档

> **文档版本：** 1.0（2026-12-21）  
> **上游文档：** 《GEOZONE_产品与技术方案整合文档.md》（唯一真源，下称"概要设计"）  
> **下游文档：** 《GEOZONE_接口文档.md》《AGENTS.md》  
> **设计目标：** 生产环境可用；遵循标准软件开发流程（概要设计 → 详细设计 → 接口契约 → 编码 → 测试 → 发布）。

---

## 1. 引言

### 1.1 目的与范围

本文档将概要设计落至可编码程度，覆盖：总体架构、数据库设计、后端模块设计、关键流程、缓存、安全、非功能、测试、部署与前端实现计划。前端客户端（Flutter Web PC 用户端与移动端共用工程）的页面级实现计划见 10.5；页面细节可另行维护，客户端接口与数据约定以《接口文档》及本文档为准。

### 1.2 参考文档

| 文档 | 作用 |
|---|---|
| GEOZONE_产品与技术方案整合文档.md | 产品范围、技术选型、实体清单（9.12）、Redis/Docker 策略 |
| GEOZONE_接口文档.md | API 契约（与本文档 3、5 章对应） |
| AGENTS.md | 开发规范与协作约束 |

### 1.3 术语

| 术语 | 含义 |
|---|---|
| 对象（Object） | 一切地图要素的统称，对应 `map_objects` 表 |
| 通用对象 / 专业表 | 通用字段在 map_objects，道路/连接器等特有属性在专业表 |
| 楼层本地坐标 | 室内几何使用的平面直角坐标（米制，SRID 0），经楼层锚定变换到 WGS84 |
| 乐观锁 | 以对象版本号检测并发修改 |
| 权限组 | 具有相同可见范围的数据集合（私有=用户，共享=workspace，公共=public） |

### 1.4 设计总原则

1. **权威数据只在 PostgreSQL/PostGIS**；Redis 只作缓存与协调（概要设计 9.6）。
2. **生产可用优先于功能堆叠**：每个设计给出可执行的安全、备份、回滚方案。
3. **演进式架构**：模块化单体起步，模块边界按可拆分标准划清（概要设计 9.5）。
4. **本文档与概要设计冲突时，以概要设计为准并在此登记差异**（见第 11 章）。

---

## 2. 总体架构设计

### 2.1 技术栈与版本基线

| 组件 | 版本基线 | 说明 |
|---|---|---|
| Python | 3.14 | 后端运行时（本机使用 Python 3.14.7） |
| FastAPI | ≥0.110 | Web 框架，Uvicorn ASGI |
| Pydantic / pydantic-settings | v2 | 校验与配置 |
| SQLAlchemy | 2.0 + GeoAlchemy2 | ORM 与 PostGIS 映射 |
| Alembic | ≥1.13 | 迁移 |
| PostgreSQL | 16 + PostGIS 3.4 | 镜像 `postgis/postgis:16-3.4` |
| Redis | 7.2 | 镜像 `redis:7.2-alpine` |
| RustFS | latest | S3 兼容对象存储（MinIO 官方镜像下架后的替代，见差异 #11） |
| Caddy | 2 | 反向代理与自动 TLS |
| uvicorn[standard] | ≥0.29 | 生产 worker 为 uvicorn，gunicorn 管理进程 |

Python 侧坐标/几何：shapely ≥2.0、pyproj ≥3.6；uuid：`uuid-utils`（生成 UUIDv7）。

### 2.2 部署架构

```
                    ┌──────────────┐
   App / Web ──────►│ proxy (Caddy) │ :443 TLS 终止
                    └──────┬───────┘
              ┌────────────┼───────────────┐
              ▼            ▼               ▼
        ┌──────────┐ ┌──────────┐  ┌──────────────┐
        │ api × N  │ │ (直通)    │  │ storage:RustFS│
        │ FastAPI  │ │          │  │ 预签名URL直连 │
        └────┬─────┘ └──────────┘  └──────────────┘
             ▼            ▼
        ┌──────────┐ ┌──────────┐
        │ db:PG16  │ │ redis:7  │
        │ +PostGIS │ │          │
        └──────────┘ └──────────┘
```

- 单机 Docker Compose 部署（概要设计 9.7）；`api` 可横向扩容到多实例（无状态，会话为 JWT）。
- 附件与平面底图通过 RustFS **预签名 URL 直传直下**，不经过 api 中转。

### 2.3 环境与配置管理

- 配置统一由 `pydantic-settings` 读取环境变量（`.env` 文件仅用于本地 dev，生产注入真实环境变量）。
- 环境分为 `dev` / `prod`，行为差异：dev 开启热重载与 CORS 全放开、prod 开启严格 CORS 域名白名单与关闭 docs 调试端点（`/docs` 可选保留内网）。
- 环境变量清单见 10.4。

---

## 3. 数据库设计

### 3.1 设计约定

| 约定 | 内容 |
|---|---|
| 命名 | 表/列 snake_case；表名复数；索引 `idx_{表}_{列}`，唯一索引 `uq_{表}_{列}` |
| 主键 | `id UUID`，应用层生成 **UUIDv7**（时间有序，B-tree 友好），列无数据库默认值 |
| 时间 | 全部 `timestamptz`，UTC 存储，接口层 ISO8601 输出 |
| 软删除 | 业务表含 `deleted_at timestamptz NULL`；查询默认过滤；30 天后由清理任务物理清除 |
| 乐观锁 | 需要并发编辑的表含 `version INTEGER NOT NULL DEFAULT 1` |
| 坐标 SRID | 室外几何 `geometry(Geometry, 4326)`；室内楼层本地几何 `geometry(Geometry, 0)`（米制平面），由楼层 `anchor` 变换到 4326；**任何 SQL 不允许跨 SRID 直接空间运算** |
| 外键 | 一律 `ON DELETE RESTRICT`（软删除策略下物理删除仅由清理任务执行） |
| JSONB | 自定义属性 `custom_attributes JSONB`，键受 `attribute_definitions` 约束（应用层校验） |
| schema | 全部表位于 public；保留按模块分 schema 的演进空间 |

> **专业表版本规则：** roads/buildings/spaces/doors/connectors 为 map_objects 的 1:1 扩展，不单独维护 version，乐观锁统一复用 map_objects.version；regions/map_layers/floors 等独立表自带 version 列。

### 3.2 ER 关系总览

```
users 1─n workspaces(个人)          users n─n workspaces(团队) via workspace_members
workspaces 1─n map_projects 1─n regions(map_objects 承载几何)
map_projects 1─n map_layers / object_types 1─n attribute_definitions
map_objects n─1 object_types; map_objects 1─1? roads(专业表)
buildings 1─n floors 1─n spaces / doors; buildings 1─n connectors(跨层)
spaces 同层互连 via connections; 附件 attachments 多态挂载
map_projects 1─n map_versions; map_objects 1─n edit_logs
users 1─n contributions 1─n reviews; permissions 多态 ACL
```

### 3.3 表结构详细设计

#### 3.3.1 身份与工作台

**users — 用户**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | UUIDv7 |
| username | varchar(32) | UNIQUE NOT NULL | 登录名，`^[a-zA-Z0-9_]{3,32}$` |
| email | varchar(255) | UNIQUE NOT NULL | 小写存储 |
| password_hash | varchar(255) | NOT NULL | Argon2id |
| nickname | varchar(64) | NOT NULL | 昵称 |
| avatar_attachment_id | uuid | FK→attachments NULL | 头像 |
| status | varchar(16) | NOT NULL DEFAULT 'active' | active / banned |
| created_at / updated_at / deleted_at | timestamptz | | |

**refresh_tokens — 刷新令牌**（概要设计 9.10 的落地）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| user_id | uuid | FK→users NOT NULL | |
| token_hash | char(64) | NOT NULL, idx | SHA-256(raw token) |
| device_info | varchar(255) | | 设备描述 |
| expires_at | timestamptz | NOT NULL, idx | 默认签发+30d |
| revoked_at | timestamptz | NULL | 撤销时间（登出/轮换检测到重放时置位） |
| created_at | timestamptz | | |

> Redis 同时保存撤销集合做快速校验（见 6.2），DB 行为权威。

**workspaces — 工作空间**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| name | varchar(64) | NOT NULL | |
| type | varchar(16) | NOT NULL | personal / team |
| owner_id | uuid | FK→users NOT NULL | personal 的唯一成员 |
| created_at / updated_at | timestamptz | | |

**workspace_members — 成员（团队空间）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| workspace_id | uuid | PK,FK→workspaces | 联合主键 |
| user_id | uuid | PK,FK→users | 联合主键 |
| role | varchar(16) | NOT NULL | owner / editor / viewer |
| created_at | timestamptz | | |

**favorites — 收藏**（多态：地点/常用地址/收藏路线，对应概要设计 §8）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| user_id | uuid | PK,FK | 联合主键 |
| target_type | varchar(16) | PK | object / route / region |
| target_id | uuid | PK | 目标 ID（多态，应用层校验目标存在性） |
| created_at | timestamptz | | |

#### 3.3.2 地图结构（室外）

**map_projects — 地图项目**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| workspace_id | uuid | FK→workspaces NOT NULL | 归属空间 |
| name | varchar(64) | NOT NULL | |
| description | text | | |
| status | varchar(16) | NOT NULL DEFAULT 'active' | active / archived |
| created_by | uuid | FK→users | |
| created_at / updated_at / deleted_at | | | |

**regions — 区域**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| project_id | uuid | FK→map_projects NOT NULL | |
| parent_id | uuid | FK→regions NULL | 树形 |
| name | varchar(64) | NOT NULL | |
| geom | geometry(MultiPolygon,4326) | NOT NULL | 区域边界，必须闭合多边形 |
| version | integer | NOT NULL DEFAULT 1 | 乐观锁（接口 PATCH 的 expected_version） |
| created_at / updated_at / deleted_at | | | |

索引：`idx_regions_project` (project_id)；GIST(geom)。

**map_layers — 图层**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| project_id | uuid | FK NOT NULL | |
| name | varchar(64) | NOT NULL | |
| order_index | integer | NOT NULL | 显示顺序 |
| default_visible | boolean | NOT NULL DEFAULT true | |
| style | jsonb | NOT NULL DEFAULT '{}' | 图层级默认样式 |
| version | integer | NOT NULL DEFAULT 1 | 乐观锁 |
| created_at / updated_at / deleted_at | | | |

**object_types — 对象类型**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| project_id | uuid | FK NULL | NULL=平台预置模板 |
| code | varchar(32) | NOT NULL | 项目内唯一（含系统类型 road/building/space/poi 等） |
| name | varchar(64) | NOT NULL | |
| icon | varchar(64) | | |
| geometry_kind | varchar(16) | NOT NULL | point / line / polygon / any |
| is_system | boolean | NOT NULL DEFAULT false | 系统类型不可删 |
| created_at / updated_at / deleted_at | | | |

唯一约束：`uq_object_types_project_code (project_id, code)`（project_id 为 NULL 时代表模板）。

**attribute_definitions — 自定义字段定义**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| object_type_id | uuid | FK NOT NULL | |
| key | varchar(32) | NOT NULL | `^[a-z][a-z0-9_]*$` |
| label | varchar(64) | NOT NULL | 显示名 |
| field_type | varchar(16) | NOT NULL | text/number/datetime/enum_single/enum_multi/bool/image/file/phone/relation/longtext |
| required | boolean | NOT NULL DEFAULT false | |
| default_value | jsonb | | |
| options | jsonb | | 枚举候选、relation 目标类型等 |
| searchable | boolean | NOT NULL DEFAULT false | 是否进入检索（概要设计 9.9：仅 text/enum 可检索） |
| schema_version | integer | NOT NULL DEFAULT 1 | 字段结构版本（概要设计 §4.4：结构变化保留版本） |
| created_at / updated_at | | | |

唯一约束：`uq_attrdef_type_key (object_type_id, key)`。结构变更只允许**追加新版本**，旧数据按历史版本解释。

**map_objects — 通用地图对象（核心表）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| project_id | uuid | FK NOT NULL | 分块下发的主过滤维度 |
| object_type_id | uuid | FK→object_types NOT NULL | |
| layer_id | uuid | FK→map_layers NULL | 可选归属图层 |
| region_id | uuid | FK→regions NULL | 室外对象归属区域 |
| parent_id | uuid | FK→map_objects NULL | 所属建筑/楼层等容器 |
| name | varchar(128) | NOT NULL | |
| description | text | | |
| geom | geometry(Geometry,4326) | NOT NULL | **室外**对象几何；室内对象见 3.3.3 说明 |
| local_geom | geometry(Geometry,0) | NULL | **室内**对象几何（楼层本地米制坐标） |
| floor_id | uuid | FK→floors NULL | indoor 对象所属楼层；NULL=室外 |
| tags | text[] | | GIN 索引 |
| style | jsonb | NOT NULL DEFAULT '{}' | |
| custom_attributes | jsonb | NOT NULL DEFAULT '{}' | 受 attribute_definitions 约束 |
| owner_id | uuid | FK→users NOT NULL | 创建者 |
| visibility | varchar(16) | NOT NULL DEFAULT 'private' | private / shared / public（受 permissions 表细化） |
| status | varchar(16) | NOT NULL DEFAULT 'draft' | draft / pending_review / published / archived |
| version | integer | NOT NULL DEFAULT 1 | 乐观锁（概要设计 7：对象级版本） |
| created_at / updated_at / deleted_at | | | |

索引：`idx_objects_project(project_id, updated_at)`；`idx_objects_type(object_type_id)`；GIST(geom)；GIN(tags)；GIN(custom_attributes jsonb_path_ops)；`idx_objects_floor(floor_id)`。

> 室内外几何双列设计：`geom`(4326) 与 `local_geom`(SRID 0) 互斥（应用层校验：floor_id 非空则 local_geom 必填且 geom 可由锚定计算冗余存储以便 bbox 联合查询——**落库时同步写入两者**，local_geom 为编辑真值，geom 为派生缓存列）。

**roads — 道路专业属性**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| object_id | uuid | PK,FK→map_objects | |
| road_class | varchar(16) | NOT NULL | village/field/mountain/urban/footpath… |
| surface | varchar(16) | | earth/gravel/concrete/asphalt |
| width_m | numeric(6,2) | | |
| slope_pct | numeric(5,2) | | |
| access_mode | varchar(16) | | foot/vehicle/both |
| vehicle_limit | varchar(64) | | 描述性限制 |
| height_limit_m / weight_limit_t | numeric | | |
| direction | varchar(16) | NOT NULL DEFAULT 'two_way' | two_way/one_way_forward/one_way_backward |
| node_refs | jsonb | | 用户绘制的路径节点引用（导航拓扑，见 4.5） |
| data_source | varchar(32) | NOT NULL DEFAULT 'user' | user/import/platform |
| verified_status | varchar(32) | NOT NULL DEFAULT 'unverified' | unverified/field_verified/platform_verified（差异登记 #16） |

**routes — 用户手绘路线**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| project_id | uuid | FK NOT NULL | |
| name | varchar(64) | NOT NULL | |
| travel_mode | varchar(16) | NOT NULL DEFAULT 'foot' | foot/vehicle |
| points | jsonb | NOT NULL | `[{lat,lng,floor_id?}]` 有序点列 |
| is_navigable | boolean | NOT NULL DEFAULT false | 手绘路线默认不可导航（概要设计 §4.4） |
| created_by / created_at / updated_at / deleted_at | | | |

**map_templates — 用户模板（概要 4.4"模板与复用"落地）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| workspace_id | uuid | FK NULL | NULL=平台模板；否则个人/团队模板 |
| name | varchar(64) | NOT NULL | |
| payload | jsonb | NOT NULL | 对象类型+字段定义+图层+样式快照（从源项目提取） |
| source_project_id | uuid | FK NULL | 模板来源项目 |
| created_by / created_at | | | |

项目创建时以 template_id 应用模板：事务内将 payload 中的类型/字段/图层复制进新项目（接口 4.2、7.5~7.7）。

**navigation_history — 导航历史（概要 7：第一版保留历史与轨迹记录）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| user_id | uuid | FK NOT NULL, idx | |
| request | jsonb | NOT NULL | origin/destination/travel_mode 快照 |
| result_summary | jsonb | | distance_m、途经建筑/楼层摘要 |
| created_at | timestamptz | NOT NULL, idx | |

#### 3.3.3 室内结构

**buildings — 建筑**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| object_id | uuid | PK,FK→map_objects | 建筑主体=地图对象 |
| building_type | varchar(32) | | mall/office/hospital/… |
| address | varchar(255) | | |
| created_at / updated_at | | | |

> 建筑几何、名称与可见权限在 map_objects；本表只存建筑专业属性。建筑入口=类型为 `building_entrance` 的 map_objects（point, parent_id=建筑）。

**floors — 楼层**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| building_id | uuid | FK NOT NULL | |
| name | varchar(32) | NOT NULL | 自由命名（B2/1F…） |
| level_index | integer | NOT NULL | 排序与相邻楼层判断（概要设计 5.3），B2=-2,1F=1 |
| plane_size | jsonb | | `{width_m, height_m}` 楼层平面尺寸；可选 `base_map` 底图校准摆放（见 10.5 P1） |
| height_m | numeric(6,2) | NULL | 楼层高度辅助属性（概要设计 3.3：可选存储，不作三维建模依赖） |
| anchor | jsonb | NOT NULL | 本地→WGS84 仿射变换 `{a,b,c,d,e,f}` 或控制点对 `[{local:{x,y}, global:{lat,lng}},…2+]` |
| base_attachment_id | uuid | FK→attachments NULL | 参考底图 |
| version | integer | NOT NULL DEFAULT 1 | 乐观锁 |
| created_at / updated_at / deleted_at | | | |

唯一约束：`uq_floors_building_level (building_id, level_index)`。
锚定变换在保存楼层/导入底图校准时由空间服务计算并固化（见 4.4）。

**spaces — 室内空间**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| object_id | uuid | PK,FK→map_objects | 几何在 map_objects.local_geom |
| floor_id | uuid | FK NOT NULL | |
| space_type | varchar(16) | NOT NULL | 基础导航空间分类：room/corridor/shop/public_area（建议值，非封闭枚举） |
| area_m2 | numeric(10,2) | | 冗余缓存，编辑时计算 |

> **自定义室内区域**（概要设计 5.3）：设备区、消防分区、办公区等用户自定义命名空间**不使用 spaces 表**，而是以自定义 object_types（geometry_kind=polygon）的 map_objects 表达（floor_id + local_geom，走接口 8.2 通用对象创建）。spaces 表仅承载参与室内导航的基础空间（需门与连接关系）；自定义区域默认不参与导航，符合"绘制自由、计算有规则"。space_type 为建议值而非封闭枚举，新增分类无需迁移。

**doors — 门/出入口**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| object_id | uuid | PK,FK→map_objects | 门=point 对象 |
| floor_id | uuid | FK NOT NULL | |
| space_a_id | uuid | FK→spaces NULL | 连接的空间之一 |
| space_b_id | uuid | FK→spaces NULL | 连接的空间之二（可为 NULL 表示通向室外/电梯厅） |
| is_entrance | boolean | NOT NULL DEFAULT false | 是否建筑入口 |
| opening_status | varchar(16) | NOT NULL DEFAULT 'unknown' | unknown/open/restricted/closed |

**connectors — 跨楼层连接器（概要设计 5.3：跨层通行唯一载体）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| object_id | uuid | PK,FK→map_objects | |
| building_id | uuid | FK→buildings NOT NULL | |
| connector_type | varchar(16) | NOT NULL | stairs/elevator/escalator/ramp |
| floor_ids | integer[] | NOT NULL | 可达楼层 level_index 集合（电梯多楼层） |
| positions | jsonb | NULL | 每层落点数组 `[{level_index,x,y}]`（接口 10.5；支持电梯等连接器的逐层落点，落地时新增） |
| from_pos / to_pos | jsonb | NOT NULL | 首/末落点镜像（= positions 首项/末项，保留 NOT NULL 兼容与导航图端点投影） |
| bidirectional | boolean | NOT NULL DEFAULT true | |
| is_open | boolean | NOT NULL DEFAULT true | |
| accessible | boolean | NOT NULL DEFAULT false | 无障碍 |
| access_restriction | varchar(64) | | |
| verified_status | varchar(32) | NOT NULL DEFAULT 'unverified' | |

**connections — 同层空间连接（概要设计 5.3：同层通行载体）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| floor_id | uuid | FK NOT NULL | 同层约束（应用层校验两端同层） |
| space_a_id | uuid | FK→spaces NOT NULL | |
| space_b_id | uuid | FK→spaces NOT NULL | |
| connection_type | varchar(16) | NOT NULL DEFAULT 'walkable' | walkable / passage |
| is_open | boolean | NOT NULL DEFAULT true | |

#### 3.3.4 协作与治理

**permissions — 多态 ACL**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| resource_type | varchar(16) | NOT NULL | project/region/layer/object |
| resource_id | uuid | NOT NULL | |
| grantee_type | varchar(16) | NOT NULL | user/workspace/public |
| grantee_id | uuid | NULL | grantee_type=public 时为 NULL |
| level | varchar(16) | NOT NULL | view/edit/manage |
| created_by / created_at | | | |

唯一约束：`uq_perm (resource_type, resource_id, grantee_type, grantee_id, level)`。
检查算法见 7.2。对象默认继承项目权限（object 无显式 ACL 时向上回溯 region→project）。

**map_versions — 项目级发布快照**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| project_id | uuid | FK NOT NULL | |
| version_no | integer | NOT NULL | 项目内递增 |
| source | varchar(16) | NOT NULL | publish / rollback |
| description | varchar(255) | | |
| manifest | jsonb | NOT NULL | 对象 ID→版本号 映射的摘要（快照按需物化，默认存 manifest + 对象版本链可重建） |
| created_by / created_at | | | |

唯一约束：`uq_version_no (project_id, version_no)`。

**edit_logs — 操作审计**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| object_id | uuid | FK NOT NULL | |
| user_id | uuid | FK NOT NULL | |
| action | varchar(16) | NOT NULL | create/update/delete/restore/publish/rollback |
| old_version / new_version | integer | | |
| summary | jsonb | | 变更字段摘要（不含全量几何） |
| created_at | timestamptz | NOT NULL, idx | 分区候选键 |

> 量大后按 `created_at` 月度分区（课设规模暂不分区，预留）。

**object_versions — 对象全量版本快照（恢复与历史的数据基础）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| object_id | uuid | PK,FK→map_objects | 联合主键 |
| version | integer | PK | 联合主键 |
| data | jsonb | NOT NULL | 该版本全量快照（通用字段 + 几何 + 专业属性） |
| created_by | uuid | FK→users | |
| created_at | timestamptz | NOT NULL, idx | |

每次对象写事务在更新 map_objects 的同时插入新版本行（同事务）。edit_logs 只存审计摘要，**历史内容以本表为准**；map_versions.manifest 的 (object_id, version) 指向本表，项目级回滚与对象级恢复（接口 8.7/4.8）均读取本表重放。容量控制：默认每对象保留最近 50 版，超出由清理任务归档（与概要设计 7"第一版不承诺全图任意时点回滚"一致）。

**contributions — 公共贡献**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| user_id | uuid | FK NOT NULL | |
| contribution_type | varchar(16) | NOT NULL | add / modify / fix |
| payload | jsonb | NOT NULL | 对象快照（含几何与属性） |
| target_object_id | uuid | FK NULL | modify/fix 时的目标 |
| status | varchar(16) | NOT NULL DEFAULT 'draft' | 见 5.5 状态机 |
| reject_reason | varchar(255) | | |
| submitted_at / reviewed_at / reviewed_by | | | |
| created_at / updated_at | | | |

**reviews — 审核记录**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| contribution_id | uuid | FK NOT NULL | |
| reviewer_id | uuid | FK NOT NULL | |
| decision | varchar(16) | NOT NULL | approve / reject |
| comment | text | | |
| created_at | | | |

#### 3.3.5 附件

**attachments — 附件元数据（含平面底图 FloorPlanAsset）**

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | uuid | PK | |
| owner_id | uuid | FK→users NOT NULL | 上传者 |
| kind | varchar(16) | NOT NULL | image / file / floor_plan |
| file_key | varchar(255) | NOT NULL UNIQUE | 对象存储键 `attachments/{yyyy}/{uuid}/{filename}` |
| filename | varchar(255) | NOT NULL | 原始名 |
| mime | varchar(64) | NOT NULL | 白名单校验（见 7.3） |
| size_bytes | bigint | NOT NULL | ≤20MB |
| width / height | integer | | 图片 |
| checksum | char(64) | | SHA-256 |
| created_at / deleted_at | | | |

### 3.4 枚举字典

所有枚举在应用层以 `str Enum` 定义并与本表对齐（接口文档附录 B 同步）。数据库列用 varchar + CHECK 约束（迁移中生成），禁止 PG 原生 ENUM 类型（迁移改值困难）。

### 3.5 迁移策略（Alembic）

1. 迁移文件纳入版本控制，命名 `{rev}_{ticket}_{slug}.py`。
2. **Expand-Contract 两阶段**：加列/加表先发布（Expand），下个版本再删旧列（Contract）；禁止单次迁移里既加又删。
3. 生产执行：发布流程中独立步骤 `alembic upgrade head`（概要设计 9.7），不在 api 启动时自动跑。
4. 回滚：镜像回退 + `alembic downgrade -1`（仅限非破坏性迁移；破坏性迁移必须提供 downgrade 为 no-op + 数据补偿脚本）。
5. **循环外键处理**：users.avatar_attachment_id 与 attachments.owner_id 互相引用——迁移先建 attachments（owner_id→users 的 FK 此时 users 已建），users.avatar_attachment_id 的 FK 通过后续独立 `ALTER TABLE ADD CONSTRAINT` 添加；所有迁移按依赖拓扑排序执行。

### 3.6 容量与索引策略

- 初始单库；`edit_logs`、`map_objects` 为增长主力，预留按 `project_id` 或时间的分区方案。
- 空间索引：`map_objects.geom` GIST；`regions.geom` GIST。
- pg_trgm：`CREATE EXTENSION pg_trgm;` + `idx_objects_name_trgm ON map_objects USING gin (name gin_trgm_ops)`。
- 检索型 GIN：tags、custom_attributes（jsonb_path_ops）。

---

## 4. 后端模块设计

### 4.1 分层与依赖规则

```
api/（路由+Pydantic 出入参）
  └─► services/（业务逻辑、事务边界、权限判断）
        └─► repositories/（SQLAlchemy 查询）
              └─► models/（ORM）
spatial/ navigation/ 为 services 可调用的领域库，不反向依赖 api。
```

规则：api 不直接 import repositories；services 不 import fastapi.Request。

### 4.2 core 模块

| 组件 | 职责 |
|---|---|
| config.py | pydantic-settings，环境变量装载与校验（见 10.4） |
| security.py | Argon2id 哈希、JWT 签发/校验（HS256，claims: sub/jti/type/exp） |
| deps.py | get_db（session 依赖）、get_current_user、require_permission(resource_type, level) 工厂 |
| logging.py | 结构化 JSON 日志 + request_id 中间件（响应头 X-Request-ID） |
| exceptions.py | 业务异常基类 → HTTP 映射（错误码与接口文档一致） |
| redis.py | 连接池、key 构造器、装饰器（缓存读穿/失效） |

### 4.3 领域模块清单

| 模块（api+service+repo） | 主要表 | 关键服务 |
|---|---|---|
| auth | users, refresh_tokens | 注册/登录/刷新轮换/登出 |
| projects | workspaces, workspace_members, map_projects | 项目 CRUD、归档；工作空间与成员管理（接口 4.9~4.12） |
| regions | regions | 区域树 CRUD |
| layers | map_layers | 图层 CRUD 与排序 |
| object_types | object_types, attribute_definitions, map_templates | 类型与字段定义、字段结构版本；模板保存与复用（接口 7.5~7.7） |
| objects | map_objects, roads, routes | 对象 CRUD（乐观锁）、bbox 分块查询、批量；专业表（roads/buildings/spaces/doors）读写经 objects 聚合为 `professional` 子对象（接口 8.x），connectors 走 indoor 专门接口 |
| indoor | buildings, floors, spaces, doors, connectors, connections | 楼宇/楼层/室内编辑、锚定计算 |
| search | map_objects | 名称/标签/自定义字段检索（权限过滤在 SQL） |
| navigation | 运行时图, navigation_history | 路径规划（4.5）；规划成功自动落历史（接口 12.3/12.4） |
| contributions | contributions, reviews | 提交/审核状态机 |
| sharing | permissions | ACL CRUD |
| attachments | attachments | 预签名直传直下 |
| sync | edit_logs | 离线批量同步（5.4） |
| importexport | map_objects | GeoJSON 导入导出任务（4.6） |
| favorites | favorites | 收藏 |

### 4.4 spatial 模块

1. **坐标转换**：`wgs84_to_gcj02 / gcj02_to_wgs84`（pyproj 变换或高德官方接口二次封装）；**存储一律 WGS84**，GCJ-02 仅出现在客户端展示（概要设计 9.1）。
2. **几何校验**：shapely `is_valid`；线至少 2 点、面至少 3 点闭合；自相交拒绝并返回首个问题坐标。
3. **楼层锚定**：`compute_anchor(floor)` —— 由 ≥2 个控制点拟合仿射参数；`local_to_wgs84(floor, geom)` 批量派生 map_objects.geom；楼层锚定变更后触发该层对象 geom 重算（后台任务）。
4. **bbox 查询**：`ST_Intersects(geom, ST_MakeEnvelope(...))` + `updated_at` 增量游标。

### 4.5 navigation 模块

1. **图构建**（运行时 + Redis 缓存，key 见 6.1）：
   - 同层节点：spaces 中心 + doors；边：connections 与 doors（is_open）。
   - 跨层边：connectors（is_open 且 bidirectional 处理方向）在 from_pos/to_pos 建节点。
   - 室外边：roads.node_refs 拓扑（仅 verified 或 status=published 的 road 参与默认规划）。
2. **算法**：networkx 最短路（Dijkstra/A*）起步；图规模超阈值再评估 pgRouting（概要设计 9.11）。
3. **成本**：默认距离；楼梯/坡道附加系数；travel_mode 过滤 access_mode/direction。
4. **重规划**：偏航重规划由客户端重新调用规划接口实现（接口 12.1），服务端保持无状态；路线限制（access_mode/direction/accessible_only）在图遍历成本计算时生效。
5. **历史记录**：规划成功后写入 navigation_history（请求快照+结果摘要），写失败不阻塞响应。
6. **失效**：indoor/objects 写路径在事务提交后发送缓存失效。

### 4.6 tasks 模块（异步）

- 第一版 FastAPI `BackgroundTasks`（仅小文件，概要设计 9.6）；任务状态表落 Redis（key `task:{id}`，TTL 24h）。
- 量级增大后替换为独立 worker + Redis 队列，Celery 仅在需要可靠重试时引入（同概要设计）。
- 任务状态结构统一为 `{task_id, kind, status, progress, user_id, project_id, result, error, created_at}`；`GET /tasks/{id}` 校验发起者（`user_id`，他人/不存在统一 404 `TASK_NOT_FOUND`）。导出产物只存对象键 `exports/{project_id}/{task_id}/export.{ext}`，查询时现签 10 分钟下载 URL。9.5 锚定重算任务同步纳入统一结构（`kind=floor_reanchor`）。

---

## 5. 关键流程设计

### 5.1 认证与令牌生命周期

```
注册 POST /auth/register → Argon2id 哈希入库
登录 POST /auth/login → 校验(计数限速 5/min/IP, Redis) →
  签发 Access JWT(15min, sub/jti/type=access) + Refresh Token(随机 256bit, 哈希入库+TTL30d)
刷新 POST /auth/refresh {refresh_token} →
  DB 验哈希: 未撤销未过期 → 旧 token revoked_at=now（轮换）→ 签发新对
  若检测旧 refresh 已被轮换仍再次出现 → 判定泄漏：撤销该用户全部 refresh（family 重放检测）
登出 POST /auth/logout → 当前 refresh revoked + Redis jti 黑名单至 access 过期
鉴权中间件: 校验 JWT 签名/类型/exp，并查 jti 黑名单（仅 Redis）；
  Redis 不可用时退化为纯 JWT 校验——撤销/登出生效最长延迟 = access 剩余 TTL（≤15min）；
  刷新与登出操作本身仍走 DB 行级撤销校验（见 6.3）
```

### 5.2 对象编辑与乐观锁

```
GET /objects/{id} → 返回 version=N
PUT /objects/{id} (body 带 expected_version=N)
  → UPDATE map_objects SET ..., version=N+1 WHERE id=? AND version=N
  → 0 行受影响 → 409 OBJECT_VERSION_CONFLICT + 返回最新 version 与数据
成功 → edit_logs 落审计 + 缓存失效（6.2）
```

### 5.3 编辑锁（仅在线协作）

```
POST /objects/{id}/lock → Redis SET lock:obj:{id} = {user_id, token} NX EX 300
持锁写入时携带 lock_token 校验（Lua: 值匹配才放行）
心跳续期：客户端每 120s 调 PUT /objects/{id}/lock
DELETE 释放（值匹配）；TTL 兜底防死锁
离线编辑不持锁（概要设计 8）：回线走 5.4 版本冲突检测
```

### 5.4 离线同步协议

```
客户端本地操作队列 [{action, object_id, base_version, payload, client_op_id}]
POST /sync/batch →
  服务端逐条: base_version 匹配 → 应用并 version+1 → 结果 ok(new_version)
             不匹配 → 冲突行(返回服务端当前数据) → 客户端二选一后走正常 PUT
  client_op_id 幂等去重（Redis SETNX opid:{client_op_id} 24h）
响应: {results:[{client_op_id, status: applied|conflict|duplicate}]}
```

### 5.5 公共贡献状态机

```
draft ──submit──► submitted ──approve──► published
                     │
                     └──reject──► rejected
提交者可 withdraw（submitted→draft）
published 数据由审核发布流程写入公共地图（status=published + visibility=public）
审核权限: role=reviewer（平台侧，课设阶段由管理员账号兼任）
```

### 5.6 空间数据下发

- 客户端按 `GET /projects/{id}/objects?bbox=&updated_since=` 分块拉取；响应带 ETag（项目对象最大 version 聚合哈希）与 `X-Total-Count`。
- 服务端缓存见 6.2；缓存未命中回源 PostGIS。
- 瓦片演进（万级对象后 MVT）不改变接口语义，仅新增 `GET /projects/{id}/tiles/{z}/{x}/{y}`（预留）。

### 5.7 附件上传/下载

```
上传: POST /attachments/presign {kind, filename, mime, size}
  → 服务端校验白名单/大小 → 生成 file_key → 返回 {attachment_id, upload_url(15min)}
     客户端 PUT 直传对象存储（RustFS） → POST /attachments/{id}/confirm（HEAD 校验存在+大小）
下载: GET /attachments/{id}/url → 权限校验 → 返回下载预签名 URL(10min)
访问控制: attachment 属主或资源 ACL 允许才发 URL；URL 本身短时效
```

**Bucket 初始化：** 应用启动时（lifespan）幂等调用 `ensure_bucket()`：`S3_BUCKET` 不存在则创建（RustFS 初始无桶）；对象存储不可用时仅告警、不阻塞启动（启动顺序由 compose 健康检查保证）。

**实现细则（差异登记 #17）：** `presign` 先校验再签名再落库（存储不可用不产生孤儿行），`file_key=attachments/{yyyy}/{attachment_id}/{filename}`；`confirm` 仅属主可调，HEAD 校验存在与大小（不一致或缺失返回 `UPLOAD_NOT_FOUND`，重复确认幂等；`attachments` 表按 3.3.5 不增确认状态列）；下载 URL 对属主始终放行，非属主按引用资源 view 权限（楼层底图→建筑对象、自定义字段引用→该对象）放行；预签名客户端固定 `region=us-east-1` 做本地签名，不访问 `S3_PUBLIC_ENDPOINT` 查询 bucket 区域。

### 5.8 版本发布（MapVersion）

```
POST /projects/{id}/versions {description}
  → 服务端对项目当前 published 对象集生成 manifest（object_id→version）
  → version_no 自增 → 发布缓存失效
回滚: POST /projects/{id}/versions/{no}/restore
  → 仅回滚 manifest 记录的版本号差异（对象逐个恢复，见接口文档）
  恢复动作同样走乐观锁流程，写 edit_logs(action=rollback)
```

---

## 6. 缓存设计（Redis）

### 6.1 Key 命名规范

```
gz:{env}:{slot}:{scope}:{key}
env   = dev|prod
slot  = obj|proj|search|lock|opid|task|rate|auth|nav
scope = u:{user_id}（私有数据，按用户隔离）
       | g:{group_id}（共享/公共数据，按权限组共享——概要设计 9.6 禁止公共数据按用户缓存）
       | pub（全局公共）
示例: gz:prod:obj:u:0192…:0193…      # 用户私有对象详情
     gz:prod:obj:g:ws:{workspace_id}  # 团队共享项目数据
     gz:prod:nav:pub:building:{id}     # 楼宇导航图
     gz:prod:lock:obj:{object_id}      # 编辑锁
     gz:prod:rate:login:ip:{ip}        # 登录限流计数
```

### 6.2 TTL 与失效策略表

| 数据 | Key 形态 | TTL | 失效触发 |
|---|---|---|---|
| 对象详情 | obj:u/g | 10min | 对象写事务提交后 DEL 同 key |
| 项目分块查询 | obj:g:{ws}:bbox:{hash} | 5min | 项目任意对象写后按 project 清除（SCAN 前缀） |
| 权限判断 | auth:g:{ws}:perm:{res} | 5min | permissions 写后 DEL |
| JWT jti 黑名单 | auth:pub:jti | =剩余有效期 | 自动过期 |
| 登录失败计数 | rate | 60s | 自动 |
| 幂等键 opid | opid | 24h | 自动 |
| 编辑锁 | lock | 300s | 主动释放/心跳续期 |
| 导航图 | nav | 60min | indoor/roads 写后 DEL |
| 任务状态 | task | 24h | 完成/失败后 24h |

### 6.3 降级策略

Redis 不可用时（概要设计 9.6）：读接口直查 PG（慢）；刷新/登出走 DB 行级撤销校验；**编辑锁与限流明确报错（503 RESOURCE_UNAVAILABLE），不静默放行**。

---

## 7. 安全设计

### 7.1 认证参数

| 项 | 值 |
|---|---|
| 密码哈希 | Argon2id（m=64MB,t=3,p=4） |
| 密码策略 | ≥8 位，含字母数字；错误 5 次锁定 10 分钟（Redis 计数） |
| Access JWT | HS256，TTL 15min，claims：sub/jti/type/exp/iat |
| Refresh | 随机 256bit，DB 存 SHA-256 哈希，TTL 30d，轮换 + 重放检测（5.1） |
| JWT_SECRET | ≥32 字节随机，仅环境变量注入，轮换流程：双密钥并行验签过渡 1 个周期 |

### 7.2 授权模型（检查算法）

```
check(user, resource, level):
  1) 资源显式 ACL（permissions 表）按 grantee 匹配 user 或其 workspace_role
  2) 无显式 → 向上回溯: object→layer/region→project→workspace
  3) workspace 角色基线: owner=all, editor≥edit, viewer=view
  4) visibility=public 且 status=published → 所有人 view
  5) owner_id=user → all
level 需求: 读=view, 写(含锁)=edit, 分享/删除=manage
结果缓存: auth:g:{ws}:perm:{res} 5min（见 6.2）
```

### 7.3 接口与数据安全

- 限流：登录 5/min/IP；全局 120/min/用户；写接口 30/min/用户（Redis 滑动窗口）。
- 幂等：POST 写接口支持 `Idempotency-Key` 头（opid 去重，24h）。
- CORS：prod 白名单域名；dev 全放开。
- MIME 白名单：image/jpeg, image/png, image/webp, application/pdf, application/geo+json, application/gpx+xml；单文件 ≤20MB。
- SQL 注入：仅 SQLAlchemy 参数绑定；空间查询参数走表达式白名单（bbox 数值校验）。
- 越权：所有 /objects /projects 路径统一经 require_permission 依赖注入（FastAPI Depends 工厂），禁止 service 内"忘记判权"。
- 审计：分享、发布、回滚、审核写 edit_logs/操作日志。

### 7.4 隐私与合规落地

- 私有对象缓存只进 u: 域（6.1）；日志脱敏（password/token/email 打码）。
- 账户注销：软删 30 天保留期 → 物理清除（含 attachments）。
- 公共地图发布仅演示环境（概要设计 7：无测绘资质不公开运营）。

---

## 8. 非功能设计

### 8.1 性能目标

| 指标 | 目标（概要设计 9.11 容量内） |
|---|---|
| 对象分块查询 P95 | ≤300ms（bbox 200×200 对象内） |
| 搜索 P95 | ≤500ms |
| 路径规划 P95 | ≤1s |
| api 可用性 | ≥99%（单机即满足课设） |

### 8.2 可观测性

- 日志：JSON 结构化（ts/level/logger/request_id/user_id/msg），stdout 收集；ERROR 附堆栈与 request_id。
- 健康检查：`/healthz`（进程存活）、`/readyz`（db/redis/storage 依赖探活，部署摘流依据）。
- 指标：预留 `/metrics`（prometheus-fastapi-instrumentator，可选项）。
- 慢查询：PG `log_min_duration_statement=200ms`。

### 8.3 备份与恢复

| 对象 | 策略 | RPO/RTO |
|---|---|---|
| PostgreSQL | 每日 02:00 `pg_dump -Fc`（宿主机 cron 执行，输出至独立备份目录），保留 7 天 + 每周日一份保留 4 周 | RPO 24h / RTO 2h |
| RustFS（对象存储） | 每日用 S3 同步工具（如 rclone sync / aws s3 sync）备份到独立目录，同保留策略 | RPO 24h |
| Redis | 不备份（缓存可重建；锁/限流可接受丢失） | — |

恢复演练：每季度手动执行一次备份恢复到临时库并抽查。

**每日备份脚本：** `geozone-backend/docker/daily_backup.sh`（宿主机 cron 每日 02:00 执行；PG `pg_dump -Fc` + RustFS 桶对象经 api 容器 S3 客户端流式 tar.gz + `SHA256SUMS` + manifest/LATEST；daily 保留 7 天，周日 `weekly/` 副本保留 28 天；`FORCE_WEEKLY=1` 可手动补档）。

**发布前快照（迁移前必做）：** `geozone-backend/docker/pre_release_snapshot.sh` 在 `alembic upgrade head` 前执行：记录迁移前 alembic revision、git commit/分支与 compose 镜像，产出 `$BACKUP_DIR/pre_release/<UTC 时间戳>/{geozone_<TS>.dump, rustfs_<TS>.tar.gz, SHA256SUMS, manifest.txt}`，默认在临时库执行 `pg_restore --exit-on-error` 恢复演练（比对 public 表数量与 alembic revision 后删除临时库）；任一步失败非零退出并写 `FAILED`、不更新 `LATEST`。快照不参与每日备份自动清理；线上建议 `BACKUP_DIR=/var/backups/geozone`。

### 8.4 故障降级矩阵

| 故障 | 行为 |
|---|---|
| Redis 宕 | 读降级 PG；锁/限流 503（6.3） |
| 对象存储（RustFS）宕 | 上传/下载预签名失败（503），地图数据不受影响 |
| PG 宕 | /readyz 失败摘流；全部写接口 503 |
| 单 api 实例宕 | proxy 健康检查自动摘除（多实例时） |

---

## 9. 测试策略

| 层 | 工具 | 要求 |
|---|---|---|
| 单元测试 | pytest | services/spatial/navigation 覆盖率 ≥80% |
| API 集成测试 | pytest + httpx ASGI + testcontainers(PostGIS/Redis) | 每个接口至少：正常 + 权限拒绝 + 校验失败 3 例 |
| 空间数据测试 | 固定 GeoJSON 样例集 | 坐标转换往返误差 <1e-9；锚定重建误差 <0.5m |
| 迁移测试 | CI 中对空库与上一版库各跑 `alembic upgrade` | 必须成功 |
| E2E（手动清单） | 见下 | 每阶段发布前过一遍 |

**必测关键场景**：认证轮换与重放、乐观锁冲突、离线批量同步冲突行、权限回溯（对象无 ACL 走项目权限）、缓存失效正确性、贡献状态机非法迁移（submitted→published 需审核）、楼层锚定变更后 geom 派生一致、bbox 分块不重不漏。

---

## 10. 部署与发布

### 10.1 镜像规范

多阶段构建：`python:3.14-slim` + venv → 运行层仅拷贝 venv 与 app；非 root 用户运行；镜像内**禁止任何密钥**（概要设计 9.7）。

### 10.2 Compose 编排（生产）

| 服务 | 要点 |
|---|---|
| proxy (Caddy) | 443 TLS 自动证书；反向代理 api 与对象存储域名；健康检查 |
| api | `deploy.replicas: 2`（单机 2 实例）；依赖 db/redis/storage healthy |
| db | postgis/postgis:16-3.4；命名卷 pgdata；`stop_grace_period: 1m` |
| redis | `--appendonly no`（纯缓存）；maxmemory 512mb allkeys-lru |
| storage | RustFS（`rustfs/rustfs:latest`，`/health` 探活）；命名卷 storagedata |

dev 用 `docker-compose.override.yml`：api 挂载源码 + `--reload`；db 端口暴露本机。

### 10.3 发布流程

```
feature/* → PR（CI: ruff+mypy+pytest+build）→ review → merge main
→ tag vX.Y.Z → CI 构建并推送镜像
→ 服务器: docker compose pull
→ 发布步骤: docker/pre_release_snapshot.sh（迁移前快照，见 8.3；先备份再迁移）→ alembic upgrade head（独立一次执行）
→ docker compose up -d（滚动：先起 1 新实例 readyz 通过再替换旧实例）
回滚: compose 按上一 tag 重新 up + 必要时 alembic downgrade -1（仅限非破坏迁移，3.5）
```

### 10.4 环境变量清单

| 变量 | 示例/默认 | 说明 |
|---|---|---|
| APP_ENV | dev / prod | 行为开关（2.3） |
| DATABASE_URL | postgresql+psycopg://gz:***@db:5432/geozone | SQLAlchemy DSN |
| POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB | gz / *** / geozone | db 容器初始化 |
| REDIS_URL | redis://redis:6379/0 | |
| S3_ACCESS_KEY / S3_SECRET_KEY | *** | api 与 storage 共用（compose 映射为 RustFS 的 RUSTFS_ACCESS_KEY/RUSTFS_SECRET_KEY） |
| S3_ENDPOINT | http://storage:9000 | api 侧 |
| S3_PUBLIC_ENDPOINT | https://files.example.com | 客户端直连（预签名域名） |
| JWT_SECRET | ≥32B 随机 | |
| ACCESS_TOKEN_TTL_MINUTES | 15 | |
| REFRESH_TOKEN_TTL_DAYS | 30 | |
| CORS_ORIGINS | https://app.example.com | prod 白名单 |
| LOG_LEVEL | INFO | |
| RATE_LIMIT_* | 见 7.3 | 可调阈值 |

---

### 10.5 前端客户端实现计划（Flutter Web PC 用户端 / 移动端）

**形态与范围：** 同一 Flutter 工程 `geozone-frontend/` 同时承载移动端（Android/iOS，后续打包）与 **PC Web 用户端**（桌面浏览器宽屏，当前优先实现）。首版不接入第三方地图 SDK 与商业底图密钥，使用自绘矢量地图画布（`CustomPaint` + `InteractiveViewer`）渲染项目区域、室外对象与导航路线；后续接入合规底图时仅替换渲染层底图并增加 GCJ-02 展示转换，存储与接口始终保持 WGS84。

**技术基线：**
- Flutter `3.50.4` / Dart `3.14.4`（`environment: sdk: ">=3.14.0 <4.0.0"`）。
- 首版业务依赖仅 `http`（REST）与 `shared_preferences`（token 持久化）；Flutter 3.50 模板另生成官方 `material_ui` 组件库依赖；不引入状态管理/路由框架（`ChangeNotifier` + `InheritedNotifier` + `Navigator`）与地图插件。
- 运行方式：Web 预览/构建用 `flutter run -d chrome` / `flutter build web`；API 基地址由 `--dart-define=API_BASE_URL=...` 注入，默认 `http://localhost:8000`。本地开发复用后端 dev CORS；生产经 Caddy 同域或 CORS 白名单 + HTTPS。
- 国内包镜像：`PUB_HOSTED_URL=https://pub.flutter-io.cn`；不在客户端写入任何密钥、账号或默认密码；演示数据由 `scripts/seed_demo.py` 创建。

**目录结构：**

```
geozone-frontend/
├── lib/
│   ├── main.dart
│   ├── app.dart                 # MaterialApp、主题、AppScope（InheritedNotifier）
│   ├── core/                    # config、api_client、token_store、geo_utils、theme
│   ├── models/                  # User/Workspace/Project/MapObject/Region/Layer/ObjectType/SearchResult/Favorite/Navigation
│   ├── state/                   # AppState（认证、项目上下文、地图/收藏/导航/图层数据）
│   └── ui/                      # login_page、home_shell、map_tab、favorites_tab、
│                                # navigation_tab、layers_tab、profile_tab、widgets/
├── test/                        # 模型、坐标工具、API 客户端、Widget 测试
├── web/                         # Flutter Web 入口
├── pubspec.yaml
└── README.md
```

**信息架构与响应式布局：**
- 移动端窄屏（<840dp）：底部 `NavigationBar` 五项：地图 / 收藏 / 导航 / 图层 / 我的；详情/新建/搜索结果使用底部 BottomSheet。
- **PC Web 宽屏（≥840dp）**：左侧导航栏（五项 + 项目切换） + 顶栏搜索 + 中央地图画布/内容区 + 右侧属性/图层/详情面板；同一套页面 Widget 通过 `LayoutBuilder` 断点适配，不维护第二套业务代码。
- 项目上下文：`selectedProjectId` 全局共享，地图/图层/新建对象/导航共用；切换项目后刷新该项目对象、区域、图层与对象类型。

**认证与接口接入：**
- `ApiClient` 统一处理 `Authorization: Bearer`、JSON 编解码与错误信封 `{code,message,request_id,details}` → `ApiException`。
- access token 过期（401）时自动以 refresh token 调 `/auth/refresh` 轮换并重试原请求（单飞锁防止并发重复刷新）；刷新失败清除 token 回登录页；登出先调 `/auth/logout` 再清理。
- token 持久化于 `shared_preferences`；所有几何按接口 WGS84 GeoJSON 解析；首版地图画布渲染 `geometry` 非空的室外对象与区域（室内对象待室内页面阶段接入）。

**首版（第一阶段）页面范围：**
1. 登录/注册：表单校验、接口错误提示、注册即登录。
2. 项目与工作空间：工作空间列表选择、项目列表与创建（`POST /projects`）、项目切换。
3. 地图页：对象分页拉取，绘制点/线/面与区域；平移缩放、点击选中弹详情、关键词搜索（`GET /search`）、新建点对象（`POST /projects/{id}/objects`，项目/平台类型选择）、收藏切换。
4. 收藏页：收藏列表、目标摘要、取消收藏。
5. 导航页：起点/终点对象选择、步行/车辆与无障碍开关、调用 `/navigation/plan` 展示距离/步骤/告警、导航历史查询与删除。
6. 图层页：图层列表、默认可见开关（PATCH 带 `expected_version`）、新建、删除（空图层校验错误提示）。
7. 我的：用户资料、工作空间与角色、创建团队空间入口、退出登录。

**分阶段计划（对齐概要第 10 章）：**
- 第一阶段（当前）：基础账户、项目、地图浏览/搜索/点对象新建、收藏、导航、图层、我的。
- 第二阶段：地图工作台与点线面绘制/编辑、撤销恢复、导入导出界面。
- 第三阶段：自定义对象类型、字段、模板、图层样式管理。
- 第四阶段：建筑/楼层管理与室内二维地图编辑器、连接器。
- 第五阶段：路线编辑与高级导航交互。
- 第六阶段：共享权限、贡献审核、版本历史、离线缓存（SQLite）与同步队列。
- 第七阶段：按需接入高级能力；PC Web 宽屏持续作为复杂编辑与审核的主要入口。

**测试与验收：**
- 单元测试：坐标投影/几何命中、模型 JSON 解析、API 客户端错误处理与 401 刷新重试（`package:http/testing.dart` MockClient）。
- Widget 测试：登录/注册切换、登录进入主壳、项目地图展示与新建/收藏/导航主流程（注入 `MemoryTokenStore` + MockClient）。
- 质量门禁：`flutter analyze && flutter test`；Web 构建校验 `flutter build web`；CI 在现有后端 job 之外新增 `frontend` job（Flutter 3.50.4）。
- 端到端冒烟：Chrome 打开 Web 预览连接本地 API，完成 登录 → 创建项目 → 新建点对象 → 地图选中 → 搜索 → 收藏 → 规划路线 → 图层开关/新建 → 退出 全流程；演示账号由 `scripts/seed_demo.py` 创建。

---

**室内二维地图编辑器落地（2026-12-22，原阶段四核心提前实施，M1~M6）：** 后端新增只读接口 `GET /api/v1/buildings/{building_id}/connectors`（`ConnectorService.list_connectors`，权限跟随建筑 view，过滤软删对象，不改表结构）；前端新增 `core/local_projection.dart`（本地米制↔画布投影/多边形几何解析与闭合）、`models/indoor.dart`、`state/indoor_editor_state.dart`、`ui/indoor_workbench_page.dart`（建筑列表→楼层条/工具栏/画布/属性面板）、`ui/widgets/indoor_canvas.dart` 与 `indoor_dialogs.dart`；地图页新增「室内地图」入口与建筑对象详情「进入室内编辑」，编辑器为独立页面路由（主导航保持五项）。M1 建筑与楼层；M2 本地二维画布；M3 空间与门；M4 同层连接；M5 锚定校准（控制点对/仿射 + `/tasks/{id}` 轮询 + 完成后刷新）；M6 跨层连接器（列表/新建/编辑/删除）。范围：P0 不含底图上传校准（`base_attachment_id`）与自定义室内对象/区域绘制（P1）；顶点拖拽编辑仅单环 Polygon，MultiPolygon/带洞空间以属性/重绘为主。质量门禁：`flutter analyze`、`flutter test`（新增 `local_projection_test` 9 例、`indoor_editor_state_test` 1 例、`app_flow_indoor_test` 1 例）、`flutter build web --release`；真实后端联调（`LIVE_API=true`）已扩展室内全流程与楼层删除守卫。

**楼层底图上传校准（2026-12-22，P1）：** 复用 14.x 附件链路：`POST /attachments/presign`（kind=`floor_plan`，JPG/PNG/WebP，≤20MB）→ 预签名 PUT 直传 → `confirm` → `PATCH /floors/{id}` 绑定 `base_attachment_id`；校准摆放存放在既有 JSONB `floors.plane_size.base_map`（`{center_x_m, center_y_m, width_m, height_m, rotation_deg?}`，中心/尺寸为本地米制、旋转为逆时针度数），不新增表列、不做迁移。后端 `PlaneSize` 扩展可选 `BaseMapPlacement` 校验（>0、有限数、旋转 -360~360、禁止额外键），`model_dump(exclude_none=True)` 保持无 `base_map` 时响应结构不变。前端：`core/picked_file.dart` + `file_picker*.dart` 用 `dart:js_interop` 调隐藏 `<input type="file">`（未新增依赖；非 Web 平台 stub 明确提示不支持）；`core/api_client.dart` 新增 `uploadToPresignedUrl/fetchBytes`；`state/indoor_editor_state.dart` 新增 `uploadFloorPlan/updateFloorBaseMap/removeFloorPlan` 与按楼层加载（`GET /attachments/{id}/url`→取字节→`ui.instantiateImageCodec` 解码，带请求代次防串层，清理释放 `ui.Image`），旧数据仅绑定未校准时按平面尺寸/图片比例推导默认居中摆放；`ui/widgets/indoor_dialogs.dart` 新增「楼层底图与校准」对话框（选择/更换/移除底图、预览、宽/高/锁定比例/旋转/中心 X/Y、错误提示）；`ui/widgets/indoor_canvas.dart` 在网格下绘制底图（含旋转/缩放/透明叠加、未加载时虚线占位）并把底图四角纳入包围框；工作台楼层条新增「楼层底图」按钮。RustFS S3 监听器新增 `RUSTFS_CORS_ALLOWED_ORIGINS`（主 compose 默认空，dev 覆盖编排默认 `*`，生产填前端 origin）以支持浏览器直传/直读预签名 URL。

**自定义室内对象与区域绘制（2026-12-22，P1）：** 复用 8.2 通用对象接口（`floor_id + local_geometry`，几何类型 point/line/polygon，本地米制、SRID 0，派生 WGS84 geom 参与 bbox 查询）；前端室内编辑器工具栏新增「绘制点 / 线 / 区域」三个工具：选择或快速创建项目自定义对象类型（`GET/POST /projects/{id}/object-types`，几何类型匹配或 `any`），点单击落点、线连续加点（≥2 点）、面连续加点（≥3 点）后「完成对象」；画布按类型绘制点/线/面（自定义洋红色 `C2185B`），命中优先 门 > 连接器 > 自定义对象 > 空间，选中后编辑名称/描述（`PATCH /objects/{id}`），单环面/线支持顶点拖拽改几何；侧边栏新增「自定义对象」列表与详情（编辑/删除）。状态层新增 `projectTypes/loadProjectTypes/createObjectType/geometryKindOf/customObjects/createCustomObject/updateCustomObjectAttrs/updateCustomObjectGeometry`。未改表结构、未新增依赖、未改后端契约。测试：前端 `indoor_editor_state_test`（自定义对象全流程 + 乐观锁 + 删除）、`app_flow_indoor_test`（点/线/面绘制 Widget 流程）；后端 `test_custom_indoor_object_via_generic_objects`（创建/派生 bbox/更新/类型不匹配 422/删除）。

**室外地图编辑器（2026-12-22，第二阶段核心）：** 地图页新增编辑工具栏，支持「浏览 / 绘制（点线面）/ 顶点编辑」三种模式与撤销/恢复：绘制前选择或快速创建项目对象类型（几何类型匹配，`GET/POST /projects/{id}/object-types`），点单击落点、线连续加点（≥2）、面连续加点（≥3）后「完成」并命名保存，走 `POST /projects/{id}/objects`（WGS84 `geometry`）；顶点编辑走 `PATCH /objects/{id}`（`expected_version` 乐观锁），支持 Point/LineString/单外环 Polygon 顶点拖拽；撤销/恢复针对顶点几何变更（记录旧/新几何，撤销=PATCH 旧、恢复=PATCH 新，均按当前最新对象版本执行）；详情面板新增「编辑几何 / 删除」。新增 `state/map_edit_controller.dart`（模式状态机 + 草稿/几何构建 + 撤销恢复栈）；`MapCanvas` 扩展绘制草稿预览、编辑顶点手柄、落点与拖拽手势（编辑/绘制态禁用平移、保留滚轮/双指缩放）。未改后端。测试：`map_edit_controller_test`（3 例）、`app_flow_map_edit_test`（绘制面→编辑→撤销/恢复→删除 Widget 流程）。

**首版实现状态（2026-12-22）：** 已落地 `geozone-frontend/` 第一阶段（登录/注册、项目与空间、地图浏览/选中/详情/搜索/新建对象/收藏、收藏页、导航规划与历史、图层、我的）。实现约定：`material_ui` 为 Flutter 3.50 模板拆分的官方 Material 组件库；对象类型为空的项目在新建对象对话框中提供内联快速创建基础类型（点/线/面），已有类型时按 `geometry_kind` 生成示例几何；地图为自绘矢量画布（区域/室外对象/导航室外折线），室内对象与编辑能力在后续阶段接入。质量门禁：`flutter analyze`、`flutter test`（geo_utils/models/api_client/app_flow 共 30 个用例）、`flutter build web --release`；另有默认跳过的真实后端联调测试 `test/live_backend_test.dart`（`--dart-define=LIVE_API=true`）。CI 见 `.github/workflows/ci.yml` 的 `frontend` job。

---

## 11. 与概要设计的差异登记

| # | 差异 | 理由 |
|---|---|---|
| 1 | 新增表：refresh_tokens、workspace_members、favorites | 认证/团队空间/收藏功能的落地需要，概要 9.12 未列出 |
| 2 | POI 不单独建表，以 object_types(code=poi) 的 map_objects 表达 | 概要 9.12 列为实体；通用对象模型下单独表无增益（概要 §4.4 通用对象原则） |
| 3 | FloorPlanAsset 并入 attachments(kind=floor_plan)，锚定存 floors.anchor | 同上 |
| 4 | 室内几何双列（local_geom 真值 + geom 派生） | 概要只说"本地坐标系+锚定"；本设计补齐查询与一致性方案 |
| 5 | connectors 用 floor_ids/pos 表达，不落 nav 节点表 | 图运行时构建（4.5），符合概要 5.3"组合成导航图" |
| 6 | 新增 object_versions 表（复查补） | edit_logs 仅存审计摘要，无法支撑恢复；本表是对象级恢复（接口 8.7）、项目级回滚（4.8）与 map_versions.manifest 的数据基础 |
| 7 | regions/map_layers/floors 补 version 列（复查补） | 接口 PATCH 的 expected_version 需要独立表乐观锁；专业表复用 map_objects.version |
| 8 | 新增 map_templates 表（覆盖核对补） | 概要 4.4"用户保存模板并复用"需要持久化；原仅有平台模板 |
| 9 | 新增 navigation_history 表（覆盖核对补） | 概要 7"第一版保留导航历史与轨迹记录"落地 |
| 10 | favorites 改多态 target_type/target_id（覆盖核对补） | 概要收藏含地点、常用地址与收藏路线；routes/regions 为独立表，单 object_id 无法表达 |
| 11 | 对象存储实现 MinIO → RustFS（2026-12-22） | MinIO 官方 Docker 镜像全渠道不可得（Docker Hub/quay/镜像源）；改选 S3 兼容的 RustFS，S3 API + 预签名协议与 `S3_*` 配置不变，应用代码仅保留 minio-py SDK 作 S3 客户端；仅 compose storage 镜像与容器环境变量调整 |
| 12 | 接口实现细化（2026-12-22，8.x 落地时） | ① `object_versions.data` 增 `"professional"` 子键承载 roads/buildings/spaces/doors 快照，项目/对象回滚同步恢复专业行；② 离线同步 create 的 `payload.project_id` 必填、可选 `object_id` 供客户端预生成 ID，失败操作返回 `status=failed` + `error` 并释放幂等键；③ 对象类型软删后同 code 重建复用原记录（清空旧字段）；④ 平台预置对象类型暂无种子数据（`/object-types/platform` 返回库中已有行）；⑤ PATCH 室内对象自动重算派生 geom 并同步 space 面积/door·space 楼层 |
| 13 | connectors 新增 `positions` 列 + 室内平台类型懒创建（2026-12-22，9.x/10.x 落地时） | ① 接口 10.5 用 `positions: [{level_index,x,y}]` 表达电梯等连接器的逐层落点，原 from_pos/to_pos 两列无法承载 3 层以上；新增迁移 `8f2c4a91d6b3`（`ALTER TABLE connectors ADD COLUMN positions jsonb`），from_pos/to_pos 保留为首/末落点镜像语义不变；② 平台预置类型 `building / building_entrance / space / door / connector` 由室内接口首次调用时按需幂等创建（`project_id NULL, is_system=true`，事务级 advisory lock 串行化）；③ 软删楼层时将 `level_index` 移入墓碑区间（≤ -1000），使原序号可被重建楼层复用（唯一约束 `uq_floors_building_level` 为全表约束） |
| 14 | 室内对象引用完整性守卫（2026-12-22） | ① 8.5 删除对象新增守卫（422 + details 计数）：任意对象存在子对象→children；建筑有未删楼层→floors、未删连接器→connectors；空间被未删门→doors、同层连接→connections；门/连接器/同层连接无入向引用，删除不拦截；② 门的 `space_a_id/space_b_id` 必须与门同楼层（8.2/8.4/10.3/快照恢复一致校验）；③ 跨层连接器禁止经 8.2 或 8.9 同步创建（走 10.5）、禁止经 8.4 改几何/楼层/专业属性（走 10.6）、禁止 8.7 版本恢复（快照不含 connectors 专业数据） |
| 15 | 搜索/导航/收藏细化（2026-12-22，11~13 落地时） | ① 搜索 11.1：scope 可逗号组合，默认 mine+workspace（workspace = 可访问项目对象 + 显式 ACL 对象/区域/图层；public = 任意项目 public+published）；attrs 支持 eq/in/like/gt/lt/gte/lte/between，数值按数值比较、其余文本比较，单次最多 20 条；q 以 pg_trgm similarity>0.05 或 ILIKE 匹配名称/标签；有 q 按相似度降序、无 q 按 updated_at 降序；② 导航 4.5/12.1：不引入 networkx，以标准库 heapq 实现 Dijkstra；室外道路以几何首末点为节点（共享坐标自动连通），`node_refs` 约定为 `[起点ref, 终点ref]` 字符串数组用于跨道路拓扑合并（原文档未定义其结构）；室外端点/建筑入口按 500m 内最近点吸附道路，落点位于道路内部时按单行/双行方向拆分有向边；仅 `is_entrance=true` 且非 closed 的门经锚定投影 WGS84 衔接室内外；`travel_mode=vehicle` 仅用 `access_mode` 为 vehicle/both（空视为不限）的道路与 elevator/ramp 连接器；连接器竖向高差默认楼层高 3.5m，系数 楼梯1.5/坡道1.25/扶梯1.1/电梯1.0；steps 按同楼层/同室外连续段合并；`accessible_only=true` 存在普通路径但无无障碍路径时返回 422 ROUTE_NO_ACCESSIBLE_PATH，否则 404 ROUTE_NOT_FOUND；③ 导航图 Redis 缓存（nav:pub:building:{id}，60min）及写路径失效链路本批暂缓（与权限/对象缓存一致，当前运行时构图/直查）；④ 收藏 13：列表含 `summary` 目标摘要，目标删除/失权时为 null 且仍计入 total；DELETE 幂等 204；⑤ 手绘路线 GET 返回数组（无分页），PATCH 忽略 is_navigable；⑥ 12.3 历史 result_summary 增加 step_count |
| 17 | 附件模块细化（2026-12-22，14.x 落地时） | ① 14.1：filename 去首尾空白并拒绝路径分隔符/控制字符/`.`/`..`；mime 去参数转小写后比对 7.3 白名单（`image/jpeg,image/png,image/webp,application/pdf,application/geo+json,application/gpx+xml`）；`size_bytes ∈ [1, 20MB]`；`file_key=attachments/{yyyy}/{attachment_id}/{filename}`；先签名生成 upload_url 再落元数据（存储不可用返回 503 且不落行）；② 14.2：仅属主可确认（他人 403），HEAD 校验存在且大小等于声明值，否则 404 `UPLOAD_NOT_FOUND`（大小不符 details={expected,actual}）；attachments 表不加确认状态列，重复确认幂等；③ 14.3：属主始终可下载；非属主仅当引用资源可 view 时放行（`floors.base_attachment_id` 对应建筑对象可 view，或 `map_objects.custom_attributes` 文本包含附件 ID 的对象可 view，候选对象最多 50 个）；④ `core/storage.py` 预签名客户端固定 S3 region=`us-east-1` 本地签名，避免容器内访问 `S3_PUBLIC_ENDPOINT`（客户端域名）查询 bucket 区域导致签名失败（同时修复用户头像预签名 URL 在容器内为空的问题） |
| 18 | 导入导出细化（2026-12-22，15.x 落地时） | ① 导出：`format` 支持 `geojson|gpx`，`include` 省略/空视为三类全选；`region_id` 导出区域子树 `region_id` 命中或 `ST_Intersects` 命中的对象及关联楼层/连接器；GeoJSON 产物含 `metadata/features/object_types/layers/floors?/connectors?/attachments`（附件清单不传文件）；GPX 1.1 仅 `wpt/trk`、面等跳过；产物写 RustFS `exports/{project_id}/{task_id}/export.{ext}`；② 任务：状态统一落 Redis `task:pub:{id}` TTL 24h，`GET /tasks/{id}` 仅发起者（他人/不存在 404 `TASK_NOT_FOUND`），导出下载 URL 查询时现签 10 分钟；9.5 锚定任务同步统一结构（`kind=floor_reanchor`）；③ 导入：仅 geojson、仅附件属主可发起；对象新增新 UUID 并重映射 parent/floor/门→空间引用；类型按平台预置>目标项目已有>全局平台>按导出定义创建；图层按 name 复用/新建；楼层与连接器按扩展段重建（base_attachment_id 置空、附件不传输、region 仅目标项目同 ID 保留）；逐条失败进 `errors`（截断 100 条 + `errors_count`），顶层解析失败任务 failed；④ 新增 `app/tasks/` 后台任务模块与 `core/storage.put_bytes/get_object_bytes` |
| 16 | verified_status 列宽修正（2026-12-22） | `roads` 与 `connectors` 的 `verified_status` 原为 `varchar(16)`，无法容纳设计枚举值 `platform_verified`（17 字符）；迁移 `b7e4c2a91f03` 拓宽为 `varchar(32)`（仅放宽长度、不重写表；downgrade 对含超长值的数据明确报错）。模型与表结构定义同步为 `varchar(32)`。 |
| 19 | 分享与权限 ACL 细化（2026-12-22，16.x 落地时） | ① 16.1/16.2 响应字段：`id/resource_type/resource_id/grantee_type/grantee_id/grantee_name/level/created_by/created_at`（`grantee_name` 为授权用户昵称/工作空间名，public 为 null）；② 16.2 `user/workspace` 必填 `grantee_id` 且目标存在（软删用户视作不存在，否则 404 `GRANTEE_NOT_FOUND`）；`public` 禁止携带 `grantee_id`（422）；重复授权按唯一键（resource_type/resource_id/grantee_type/grantee_id/level）判定 409 `PERMISSION_REDUNDANT`，因 PG 唯一约束对 NULL 不判等，public 由服务层显式查重；同一 grantee 可追加不同 level、判定取最高级；③ manage 判定：project 用 `require_project`，region/layer 新增 `region_role/layer_role`（显式 ACL → project → workspace），object 用 `object_role`；资源不存在 404、无权 403；④ 16.3 记录或所属资源不存在均 404；⑤ 权限结果 Redis 缓存（`auth:g:{ws}:perm:{res}`）继续暂缓，ACL 写入实时生效（权限判定实时查库），待缓存 key 与成员角色变更失效链路完整后统一启用；⑥ 授权/撤销写 `geozone.permission` 操作日志 |
| 20 | 公共贡献与审核细化（2026-12-22，17.x 落地时） | ① 审核员由环境变量 `REVIEWER_USERNAMES`（逗号分隔 username，默认空）指定，配置注入 compose api 环境；② 贡献快照字段白名单：`name/description/geometry/local_geometry/floor_id/layer_id/region_id/parent_id/tags/style/custom_attributes/professional`，`visibility/status/owner_id/version/id/project_id/object_type_id` 等平台管理字段忽略并在发布时强制 `visibility=public`、`status=published`，`attributes_bypass` 不允许贡献使用；③ 17.1：`add` 必含 `project_id/object_type_id/name` 与几何且禁止 `target_object_id`，`modify/fix` 必含 `target_object_id` 且 payload 至少 1 个可更新字段；项目/类型/目标不存在 404；④ 17.2/17.3 仅本人可提交/撤回，非法状态迁移统一 409 `CONTRIBUTION_STATUS_INVALID`；17.4 分页返回 `Page[ContributionOut]`（reviewer 全部、其他人仅本人，可按 status 过滤）；⑤ 17.5：仅 reviewer 可审核；approve 原子执行「写公共对象（add 经 `_create_impl` 新建 owner=审核员；modify/fix 经 `_apply_update(commit=False)` 更新并强制 public/published）+ 生成项目级 `map_version`（锁项目行串行 version_no，source=publish，manifest 为最新 published 集）+ 更新贡献状态 + 写 `reviews`」，`published_object_id` 仅审核响应返回；reject 记 `reject_reason=comment`（comment ≤255）；⑥ `ObjectService._apply_update` 新增 `commit` 参数（默认 True 兼容既有调用）以支持审核事务内合并；⑦ 分享/审核操作写 `geozone.contribution` 日志 |

| 21 | Redis 业务缓存与失效链路落地（2026-12-22，补遗留项） | ① 统一失效模块 `services/cache_invalidation.py`：`cache_delete_pattern/cache_delete_prefix` 以 SCAN 分批删除，Redis 异常吞掉按缓存缺失/删除失败处理（TTL 兜底）；② 对象详情（`obj:u:{uid}:{oid}` 私有对象 / `obj:g:{ws}:{oid}` shared+public，TTL 10min）在权限校验后读写，写路径按 `obj:*:{oid}` 清理；③ 项目分块（`obj:g:{ws}:bbox:{hash}`，hash 含 project_id 与全部查询参数，仅项目成员走缓存，TTL 5min），对象写后按工作空间前缀清理；④ 权限结果（`auth:g:{ws}:perm:{hash}`，hash 含资源类型/ID/用户，TTL 5min）覆盖 `project_roles/region_role/layer_role/object_role`，ACL 写、成员 add/update/remove、对象写（可见性/归属/区域/图层可能变化）后按工作空间前缀清理；⑤ 导航图缓存（`nav:pub:building:{id}`，TTL 60min）缓存该建筑室内导航数据（楼层/空间/门/同层连接/跨层连接器 + 本地几何 WKT），道路仍实时按权限查询；楼层/锚定/连接/空间/门/连接器/建筑写与导入楼层后按建筑失效；⑥ 对象详情失效覆盖创建/更新/删除/版本恢复/同步/导入/审核发布/楼层锚定重算；Redis 不可用时读降级 DB，限流与编辑锁仍 503 不降级 |
| 22 | 平台预置类型种子与每日备份脚本（2026-12-22，补遗留项） | ① 启动 lifespan 与 `GET /object-types/platform` 幂等写入 5 个平台预置类型种子（building/building_entrance/space/door/connector，`project_id NULL, is_system=true`，事务级 advisory lock 串行化）；室内接口仍保留单类型懒创建；② 新增 `docker/daily_backup.sh`（cron 每日 02:00）：PG `pg_dump -Fc` + RustFS 经 api 容器 S3 客户端流式 tar.gz（`docker/backup_rustfs.py`，仅 stdout 输出归档字节）+ SHA256SUMS + manifest/LATEST；保留 daily 7 天、周日 weekly 副本 28 天（`cp -al` 硬链，失败回退复制），仅清理匹配时间戳命名的旧目录；失败非零退出且不更新 LATEST；③ 审核员未配置时启动 warning 提示（不阻塞启动） |

| 23 | 新增 PC Web 用户端（Flutter Web 宽屏）与前端实现计划（2026-12-22） | 概要设计原目标客户端为 Android/iOS；用户确认增加 PC 用户端，采用 Flutter Web 桌面浏览器宽屏形态，与移动端共用 `geozone-frontend/` 工程和业务代码；首版自绘矢量地图画布（不引入商业地图 SDK/密钥），依赖仅 `http` + `shared_preferences`；页面范围、响应式布局（移动底部导航 / PC 左导航+中地图+右属性栏）、分阶段计划与测试要求见 10.5；不改变后端接口协议、数据库结构与坐标约定 |
| 24 | 前端第一阶段落地（2026-12-22） | ① `geozone-frontend/` 按 10.5 实现第一阶段页面，并补充：项目无对象类型时新建对象对话框内联快速创建类型（`POST /projects/{id}/object-types`，点/线/面），新建对象几何按 `geometry_kind` 自动生成；② 对象详情提供「设为起点/终点」并跳转导航页，室外导航段绘制到地图页；③ 搜索面板提供「含公开」开关（`scope=mine,workspace,public`）；④ 登录态仅持久化 access/refresh token（`SharedPreferences`），不保存密码；⑤ 模板生成的 `material_ui` 为 Flutter 3.50 官方拆分组件库，未引入第三方状态管理/路由/地图 SDK；⑥ CI 新增 `frontend` job（Flutter 3.50.4：pub get、analyze、test、build web） |
| 25 | 室内二维地图编辑器提前落地（2026-12-22，M1~M6） | ① 新增只读接口 `GET /api/v1/buildings/{building_id}/connectors`（`ConnectorService.list_connectors`，权限跟随建筑对象 view、过滤已软删对象、按 name/id 排序；接口文档 10.7；不改表结构）；② 前端独立路由 `IndoorWorkbenchPage`：建筑列表/新建（可选经纬度点）、楼层条（新建/编辑/删除，`level_index`/`plane_size`/层高）、工具栏（选择/绘制空间/放置门/连接空间）、右侧属性与列表；地图页工具栏「室内地图」入口与建筑详情「进入室内编辑」；③ 自绘 `IndoorCanvas`：`LocalProjection` 本地米制投影（y 轴向上翻转）、网格与比例尺、平面边界、空间/门（入口/开闭）/同层连接（开闭线型）/连接器（当前层落点）、草稿多边形与闭合提示、滚轮缩放、拖拽平移、点击命中（门 > 连接器 > 空间）、选中单环空间顶点拖拽后 PATCH `local_geometry`（以按下位置命中顶点）；④ 锚定对话框支持 ≥2 控制点对或仿射 a~f，`PUT /anchor` 后每 500ms 轮询 `/tasks/{id}`（上限 60 次）至 done/failed，完成后刷新并提示重算数量；⑤ 门编辑走 `PATCH /objects/{id}`（`local_geometry` + `professional.door` 四字段）；连接器对话框选 ≥2 层与逐层 x/y 落点（默认平面中心）；⑥ 显式版本冲突自动刷新对应数据后提示；P0 不含 `base_attachment_id` 底图校准与自定义室内对象/区域绘制（P1）；⑦ 测试新增 local_projection（9）/indoor_editor_state（1）/app_flow_indoor（1，含顶点拖拽），测试夹具抽取 `test/fake_backend.dart`，live 联调扩展室内全流程 |
| 26 | 楼层底图上传校准 P1（2026-12-22） | ① 校准摆放存 `floors.plane_size.base_map`（JSONB 扩展，不新增列/不迁移）：`{center_x_m, center_y_m, width_m, height_m, rotation_deg?}`；后端 `PlaneSize` 扩展 `BaseMapPlacement` 校验（宽高>0、有限数、旋转 -360~360、extra=forbid），无 base_map 时响应仍仅 `{width_m, height_m}`；② 上传复用 14.1~14.3（kind=floor_plan，JPG/PNG/WebP≤20MB），前端 Web 选择文件用 `dart:js_interop` 调 `<input type=file>`（无新依赖，非 Web stub 报不支持）；③ 客户端按绑定/替换/移除与校准保存均经 `PATCH /floors/{id}`（`expected_version` 冲突刷新），底图加载按楼层缓存 `ui.Image` 字节并防并发串层；④ 画布绘制底图旋转/缩放/位置并可拖拽顶点/缩放/平移；⑤ RustFS 新增 `RUSTFS_CORS_ALLOWED_ORIGINS` 环境变量（dev 覆盖默认 `*`，主 compose 默认空、生产显式白名单），不改变接口契约 |
| 27 | 自定义室内对象/区域绘制 P1（2026-12-22） | ① 复用 8.2 通用对象（floor_id + local_geometry，point/line/polygon，未改表/契约）；② 前端室内编辑器新增「绘制点/线/区域」工具，选择或快速创建项目自定义类型（`GET/POST /projects/{id}/object-types`，几何类型匹配或 any）；点单击落点、线≥2 点、面≥3 点完成；③ 画布按类型绘制（自定义 `C2185B` 洋红）、命中优先 门>连接器>自定义>空间、单环面/线顶点拖拽改几何、选中详情编辑/删除；④ 状态层新增 projectTypes/customObjects 及创建/属性/几何更新方法；⑤ 后端新增回归用例（创建/派生 bbox/更新/类型不匹配/删除） |
| 28 | 室外地图编辑器（2026-12-22，第二阶段核心） | ① 前端地图页新增「绘制点/线/面」与「编辑几何」模式，绘制走 `POST /projects/{id}/objects`、顶点编辑走 `PATCH /objects/{id}`（乐观锁），未改后端；② 新增 `state/map_edit_controller.dart`（模式/草稿/几何构建/撤销恢复栈）；③ `MapCanvas` 扩展绘制草稿预览、编辑顶点手柄与落点/拖拽手势（编辑态 panEnabled:false 保留缩放）；④ 撤销/恢复仅覆盖顶点几何变更（PATCH 旧/新几何，按最新版本）；⑤ 详情新增「编辑几何/删除」；⑥ 测试 map_edit_controller(3)/app_flow_map_edit(1) |
**冲突时以概要设计为准的原则不变；以上差异均为"细化不违背"。**
