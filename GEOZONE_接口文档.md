# GEOZONE（精域）接口文档

> **文档版本：** 1.0（2026-12-21）  
> **上游文档：** 《GEOZONE_详细设计.md》（数据结构、流程、错误语义以此为准）  
> **实现方式：** FastAPI 自动生成的 OpenAPI（`/docs`）为运行时快照；**本文档为契约真源**，二者不一致时以本文档为准并提 PR 修订。

---

## 1. 总则

### 1.1 协议与风格

- REST over HTTPS；JSON（UTF-8）；`GET/POST/PATCH/DELETE`（PATCH 为部分更新）。
- 路径统一前缀 `/api/v1`；资源名复数、kebab-case。

### 1.2 认证

- `Authorization: Bearer <access_jwt>`（TTL 15 分钟）。
- 无需认证的接口标注"公开"；其余均需认证。
- Token 刷新/轮换/重放语义见详细设计 5.1。

### 1.3 通用请求头

| Header | 必要性 | 说明 |
|---|---|---|
| Authorization | 受限接口必填 | Bearer JWT |
| Idempotency-Key | 可选（POST 写） | 幂等键，24h 内重复提交返回首次结果 |
| If-None-Match | 可选 | 配合 ETag 缓存（对象/分块查询） |

### 1.4 分页约定

- 请求：`?page=1&page_size=20`（page_size 上限 100）。
- 响应列表统一信封：

```json
{ "items": [], "page": 1, "page_size": 20, "total": 123 }
```

- 游标增量：分块下发类接口支持 `updated_since`（ISO8601）+ 响应 `next_since`。

### 1.5 时间与坐标

- 时间：ISO8601 UTC，如 `2026-12-21T12:00:00Z`。
- 几何：GeoJSON Geometry 对象，**一律 WGS84**（GCJ-02 转换由客户端负责，见详细设计 4.4）。
- 室内几何：GeoJSON 但坐标为楼层本地平面坐标（米，`[x, y]`），字段名统一为 `local_geometry`。

### 1.6 错误响应格式

```json
{
  "code": "OBJECT_VERSION_CONFLICT",
  "message": "对象已被他人修改",
  "request_id": "0192f3c1-…",
  "details": { }
}
```

HTTP 状态码：400 参数错误 / 401 未认证 / 403 无权限 / 404 不存在 / 409 冲突 / 413 文件过大 / 415 类型不支持 / 422 业务校验失败 / 429 限流 / 503 依赖不可用。错误码总表见附录 A。

### 1.7 限流

- 登录 5 次/分钟/IP；全局 120 次/分钟/用户；写接口 30 次/分钟/用户。
- 超限返回 `429 { "code": "RATE_LIMITED", "retry_after": 30 }`。

---

## 2. 认证模块

### 2.1 POST /api/v1/auth/register — 注册（公开）

| 请求字段 | 类型 | 必填 | 校验 |
|---|---|---|---|
| username | string | 是 | `^[a-zA-Z0-9_]{3,32}$` |
| email | string | 是 | 邮箱格式 |
| password | string | 是 | ≥8 位含字母数字 |
| nickname | string | 是 | ≤64 |

**201 响应：** 同 2.2 登录响应（注册即登录，创建个人 workspace）。
**错误：** `USERNAME_TAKEN`、`EMAIL_TAKEN`、`PASSWORD_TOO_WEAK`。

### 2.2 POST /api/v1/auth/login — 登录（公开）

| 请求字段 | 类型 | 必填 |
|---|---|---|
| username_or_email | string | 是 |
| password | string | 是 |

**200 响应：**

```json
{
  "access_token": "eyJhbGciOi…",
  "token_type": "Bearer",
  "expires_in": 900,
  "refresh_token": "rt_9f2c…",
  "user": { "id": "0192…", "username": "demo", "nickname": "演示", "avatar_url": null }
}
```

**错误：** `INVALID_CREDENTIALS`（401，不区分用户不存在/密码错误）、`ACCOUNT_LOCKED`（423，连续失败锁定）、`RATE_LIMITED`。

### 2.3 POST /api/v1/auth/refresh — 刷新（公开，轮换）

请求：`{ "refresh_token": "rt_…" }`
**200：** 同登录响应（新 token 对）。
**错误：** `REFRESH_TOKEN_INVALID`（401）、`REFRESH_TOKEN_REUSED`（401，检测重放，该用户全部 refresh 已撤销，需重新登录）。

### 2.4 POST /api/v1/auth/logout — 登出（认证）

请求：`{ "refresh_token": "rt_…" }`
**204。** 当前 access 的 jti 进入黑名单至过期。

---

## 3. 用户模块

### 3.1 GET /api/v1/users/me — 当前用户信息

**200：** `{ "id", "username", "email", "nickname", "avatar_url", "created_at" }`

### 3.2 PATCH /api/v1/users/me

请求（均可选）：`{ "nickname", "avatar_attachment_id" }` → **200**。

### 3.3 DELETE /api/v1/users/me — 注销

请求：`{ "password": "…", "confirm_text": "DELETE" }` → **204**（软删除，30 天后物理清除，见详细设计 7.4）。

---

## 4. 地图项目

### 4.1 GET /api/v1/projects — 我可访问的项目列表

查询：`?workspace_id=&q=&page=&page_size=&mine=true|false`（mine=仅我创建）。

**200（分页信封，见 1.4）：**

```json
{
  "items": [
    {
      "id": "0192…", "workspace_id": "0191…", "name": "我的村庄",
      "description": "", "status": "active", "role": "editor",
      "object_count": 132, "created_by": "0192…", "created_at": "…", "updated_at": "…"
    }
  ],
  "page": 1, "page_size": 20, "total": 1
}
```

### 4.2 POST /api/v1/projects — 创建项目（需 workspace 的 edit 权限）

请求：`{ "workspace_id", "name", "description?", "template_id?" }` → **201**（模板复制见详细设计 4.3）。

### 4.3 GET /api/v1/projects/{project_id}

**200：** 4.1 单项 + `{ "stats": { "regions": 3, "objects": 132, "floors": 5 } }`。

### 4.4 PATCH /api/v1/projects/{project_id}（manage）

请求：`{ "name?", "description?", "status?" }`（status: active/archived）。

### 4.5 DELETE /api/v1/projects/{project_id}（manage）→ 204（软删除）

### 4.6 POST /api/v1/projects/{project_id}/versions — 发布版本（manage）

请求：`{ "description": "v1 校园数据" }` → **201**：`{ "id", "version_no": 3, "created_at" }`（快照语义见详细设计 5.8）。

### 4.7 GET /api/v1/projects/{project_id}/versions — 版本列表（view，分页）

查询：`?page=&page_size=`。
**200（分页信封）：** `items[]` 为 `{ "id", "project_id", "version_no", "source", "description", "created_by", "created_at" }`，按 `version_no` 倒序。

### 4.8 POST /api/v1/projects/{project_id}/versions/{version_no}/restore — 回滚（manage）

**响应 200：** `{ "restored_objects": 12, "conflicts": [ { "object_id", "reason", "target_version", "current_version" } ] }`
（恢复按 manifest 逐对象重放 `object_versions` 快照：生成新版本号（当前+1）并写 edit_logs(action=rollback)；对象缺失/快照缺失等进入 conflicts，不影响其余对象恢复。）

### 4.9 GET /api/v1/workspaces — 我的空间列表（认证）

查询：`?page=&page_size=`（分页信封见 1.4）。
**200：** `{ "items": [ { "id", "name", "type": "personal|team", "role": "owner|editor|viewer", "member_count", "created_at" } ], "page", "page_size", "total" }`（个人空间注册时自动创建）。

### 4.10 POST /api/v1/workspaces — 创建团队空间（认证）

请求：`{ "name" }` → **201**（创建者为 owner，写 workspace_members）。

### 4.11 GET/POST /api/v1/workspaces/{workspace_id}/members — 成员管理

- GET（本空间成员，`?page=&page_size=`）：分页信封，`items[]` 为 `{ "user_id", "username", "nickname", "role", "created_at" }`（个人空间返回所有者本人）。
- POST（owner，仅团队空间）：`{ "username_or_email", "role": "editor|viewer" }` → **201**：成员对象；**错误：** `GRANTEE_NOT_FOUND`（用户不存在）、`PERMISSION_REDUNDANT`（已是成员）、`VALIDATION_ERROR`（个人空间不支持成员管理）。

### 4.12 PATCH/DELETE /api/v1/workspaces/{workspace_id}/members/{user_id}（owner）

- PATCH：`{ "role": "editor|viewer" }` → **200**：更新后的成员对象（owner 角色不可降级/变更，422 `VALIDATION_ERROR`）
- DELETE → **204**（移除成员；其已授权 ACL 同步失效，缓存按 6.2 规则清除；owner 不可移除，422 `VALIDATION_ERROR`）

---

## 5. 区域

### 5.1 GET /api/v1/projects/{project_id}/regions — 区域树（view）

**200：** `[{ "id", "project_id", "parent_id", "name", "geometry", "version", "created_at", "updated_at" }]`（平铺数组，客户端组树；geometry 为 GeoJSON MultiPolygon；`version` 用于 PATCH 的 expected_version）。

### 5.2 POST /api/v1/projects/{project_id}/regions（edit）

请求：`{ "name", "parent_id?", "geometry": <GeoJSON Polygon 或 MultiPolygon> }` → **201**：区域对象（Polygon 自动归一为 MultiPolygon）。
**错误：** `GEOMETRY_INVALID`（422，details 含 reason 与可定位时的首个问题坐标 coordinate）、`SRID_MISMATCH`（422，坐标超出 WGS84 范围/经纬度颠倒）、`NOT_FOUND`（404，父区域不存在）。

### 5.3 PATCH /api/v1/regions/{region_id}（edit）

请求：`{ "name?", "geometry?", "expected_version" }` → **200**：更新后区域对象（version+1）。
**错误：** `OBJECT_VERSION_CONFLICT`（409，details.latest_version）、`GEOMETRY_INVALID`、`SRID_MISMATCH`。

### 5.4 DELETE /api/v1/regions/{region_id}（edit，须无子区域且无对象）→ 204

**错误：** `VALIDATION_ERROR`（422，存在子区域或对象引用）。

---

## 6. 图层

### 6.1 GET /api/v1/projects/{project_id}/layers（view）— 按 order_index 排序

**200：** `[{ "id", "project_id", "name", "order_index", "default_visible", "style", "version", "created_at", "updated_at" }]`（有序数组；`version` 用于 PATCH 的 expected_version）。

### 6.2 POST /api/v1/projects/{project_id}/layers（edit）

请求：`{ "name", "default_visible"?, "style"? }` → **201**：图层对象（追加到末尾，order_index 自动递增）。

### 6.3 PATCH /api/v1/layers/{layer_id}（edit）

请求：`{ "name?", "default_visible"?, "style?", "expected_version" }` → **200**：更新后图层对象（version+1）。
**错误：** `OBJECT_VERSION_CONFLICT`（409，details.latest_version）。

### 6.4 PUT /api/v1/layers/{layer_id}/order（edit）：`{ "order_index", "expected_version" }`（同项目内整体重排）

**200：** 重排后的完整有序图层数组（项目内 0..n-1 连续编号；**凡 order_index 变化的图层 version 均 +1**，目标位置未变化时为幂等空操作、不递增版本）。
**错误：** `OBJECT_VERSION_CONFLICT`（409，details.latest_version）、`VALIDATION_ERROR`（422，order_index 越界）、`NOT_FOUND`（404）。

### 6.5 DELETE /api/v1/layers/{layer_id}（edit，空图层）→ 204

**错误：** `VALIDATION_ERROR`（422，图层下存在对象）。

---

## 7. 对象类型与属性定义

### 7.1 GET /api/v1/projects/{project_id}/object-types（view）

返回该项目自建对象类型（含字段定义）；平台预置系统类型走单独端点 `GET /api/v1/object-types/platform`（认证即可，不混入项目列表）。

**200（数组）：**

```json
{
  "id": "0193…", "project_id": "0192…", "code": "farm_plot", "name": "农田",
  "icon": null, "geometry_kind": "polygon", "is_system": false,
  "attributes": [
    { "id": "0194…", "key": "crop", "label": "作物", "field_type": "text",
      "required": false, "searchable": false, "schema_version": 1,
      "options": null, "default_value": null }
  ]
}
```

### 7.2 POST /api/v1/projects/{project_id}/object-types（edit）

请求：`{ "code", "name", "icon"?, "geometry_kind", "attributes": [ { "key", "label", "field_type", "required"?, "searchable"?, "options"?, "default_value"? } ] }` → **201**：类型对象。
约束：`code` 字母开头、`[A-Za-z0-9_]` ≤32；字段 `key` 小写字母开头、`[a-z0-9_]` ≤32 且类型内唯一；`searchable` 仅 `text/enum_single/enum_multi` 可开启；code 重复或校验失败 → `VALIDATION_ERROR`（422）。

### 7.3 PATCH /api/v1/object-types/{type_id}（edit）

- 基本信息（`name` / `icon` / `geometry_kind`）可直接修改。
- `attributes` 为增量操作：**带 `id` 修改已有字段，不带 `id` 追加新字段**（追加需 `key`/`label`/`field_type`）。
- 已有字段仅 `label` / `options` 可直接修改；修改 `key`/`field_type`/`required`/`searchable`/`default_value` 属结构变更，必须 `bump_schema_version: true`（该字段 `schema_version` +1，旧数据按历史版本解释）；未带 `bump_schema_version` 的结构变更返回 422 `VALIDATION_ERROR`。
- **200：** 更新后的完整类型对象；平台预置类型不可修改（403 `FORBIDDEN`）。

### 7.4 DELETE /api/v1/object-types/{type_id}（manage，无对象引用）→ 204

**错误：** `VALIDATION_ERROR`（422，系统预置类型不可删 / 已被对象引用）；平台预置类型 403。软删后可用同一 `code` 重建（服务端复用已软删记录）。

### 7.5 GET /api/v1/templates — 可用模板列表（认证）

查询：`?workspace_id=`。**200（数组）：** 平台模板 + 我的/团队模板 `[{ "id", "name", "workspace_id", "source_project_id", "created_at" }]`（概要 4.4 模板与复用）；指定 `workspace_id` 时仅返回平台模板 + 该空间模板（无权限 403、空间不存在 404）。

### 7.6 POST /api/v1/templates — 从项目保存模板（该项目的 edit 权限）

请求：`{ "name", "workspace_id", "source_project_id" }` → **201**：模板对象（字段同 7.5）。需对源项目有 edit 权限且对目标 `workspace_id` 有 edit 权限；服务端提取源项目的对象类型、字段定义、图层与样式快照为 payload（详细设计 map_templates）。

### 7.7 DELETE /api/v1/templates/{template_id}（模板属主或 workspace owner）→ 204

**错误：** `FORBIDDEN`（403，非模板属主且非所属空间 owner）。

> 应用模板：创建项目时传 `template_id`（见 4.2），服务端将 payload 中的类型/字段/图层复制进新项目（与 7.6 提取格式一致）。

> 应用模板：创建项目时传 `template_id`（见 4.2），服务端将 payload 中的类型/字段/图层复制进新项目。

---

## 8. 地图对象（核心）

### 8.1 GET /api/v1/projects/{project_id}/objects — 分块下发（view）

| 查询参数 | 说明 |
|---|---|
| bbox | `minLng,minLat,maxLng,maxLat`（WGS84 度；非法或越界 422 `VALIDATION_ERROR`） |
| floor_id | 指定楼层（室内分块） |
| type | 对象类型 id（UUID）或 code |
| layer_id / region_id | 过滤 |
| q | 名称子串（走 pg_trgm） |
| updated_since | 增量游标（ISO8601，严格大于该时间） |
| page / page_size | 分块内分页 |

**200 响应头：** `ETag`（过滤维度 + 分页聚合哈希）、`X-Total-Count`；请求携带匹配 `If-None-Match` 返回 **304**（仍带 ETag / X-Total-Count）。
**200 响应体（分页信封）：** `{ "items": [...], "page", "page_size", "total", "next_since" }`，`next_since` 为本页最大 `updated_at`（空页回显请求的 `updated_since` 或 null）。
**items[]（室外对象）：**

```json
{
  "id": "0195…", "project_id": "0192…", "object_type_id": "0193…", "layer_id": null, "region_id": "0196…",
  "parent_id": null, "name": "3 号温室", "description": "",
  "geometry": { "type": "Polygon", "coordinates": [ … ] },
  "local_geometry": null,
  "floor_id": null,
  "tags": ["温室"], "style": {}, "custom_attributes": { "crop": "番茄" },
  "visibility": "private", "status": "draft",
  "version": 4, "owner_id": "0192…",
  "created_at": "…", "updated_at": "…"
}
```

室内对象（`floor_id` 非空）：`local_geometry` 为楼层本地米制坐标（GeoJSON），响应中 `geometry` 为 null（WGS84 几何由楼层 `anchor` 自动派生并参与 bbox 查询）。

**professional 子对象：** 具有专业表的对象（road/building/space/door）在响应中附带 `professional` 字段，例如：

```json
"professional": { "road": { "road_class": "village", "surface": "earth",
  "width_m": 3.5, "direction": "two_way", "verified_status": "unverified" } }
```

connector 的专业数据走 10.5/10.6 专门接口，不经 professional。

### 8.2 POST /api/v1/projects/{project_id}/objects（edit）

请求：

```json
{
  "object_type_id": "0193…", "name": "3 号温室",
  "geometry": { … },          // 室外必填
  "floor_id": null,             // 室内对象填楼层，并改用 local_geometry
  "local_geometry": null,
  "layer_id": null, "region_id": null, "parent_id": null,
  "tags": [], "style": {}, "custom_attributes": {},
  "visibility": "private",
  "professional": { "road": { "road_class": "village", "width_m": 3.5 } },
  "attributes_bypass": false
}
```

服务端：几何校验（详细设计 4.4，几何类型需与对象类型 `geometry_kind` 匹配）、自定义字段按当前字段定义校验（缺必填/未知 key/类型或枚举不合法返回 `ATTRIBUTE_VALIDATION_FAILED` 且 `details.field` 指明字段；`attributes_bypass: true` 跳过校验；缺省且定义了 `default_value` 的字段自动填充）；室内对象必须提供 `floor_id` + `local_geometry`（SRID 0 本地米制）并自动派生 WGS84 `geom`；室外对象必须提供 `geometry`（WGS84）；`layer_id`/`region_id`/`parent_id`/`floor_id` 必须属于本项目；`professional` 按 object_type code 映射写入对应专业表（road/building/space/door，同事务落库；road 需 `road_class`，space 需 `space_type` 且必须室内，door 必须室内、引用的 space 需存在**并与门位于同一楼层**）；**连接器（object_type.code=`connector`）不允许经本端点或 8.9 同步创建**，须走 10.5（否则 422 `VALIDATION_ERROR`）。
**201** = 8.1 单对象（含 `professional`）。**错误：** `GEOMETRY_INVALID`、`ATTRIBUTE_VALIDATION_FAILED`（details 指明字段）、`SRID_MISMATCH`、`VALIDATION_ERROR`、`NOT_FOUND`（关联对象/类型/楼层不存在）。

### 8.3 GET /api/v1/objects/{object_id}（view）→ 8.1 单对象 + `ETag`（对象 version）

支持 `If-None-Match`，匹配返回 **304**。

### 8.4 PATCH /api/v1/objects/{object_id}（edit）

请求：可变字段任意子集（`name`/`description`/`geometry`/`local_geometry`/`floor_id`/`layer_id`/`region_id`/`parent_id`/`tags`/`style`/`custom_attributes`/`visibility`/`status`/`professional`；`custom_attributes` 为整体替换并按字段定义完整校验，`attributes_bypass` 可跳过）+ **`expected_version`（必填，版本号即 map_objects.version，专业表不单独维护版本）**。
- 室内对象改 `local_geometry`/`floor_id` 自动重算派生 `geom`（space 同步重算 `area_m2`、door/space 同步 `floor_id`）；室内转室外需提供 `geometry`（否则保留原派生几何并清除 local_geom）。
- 门（door）专业属性改 `space_a_id`/`space_b_id` 时须与门同楼层（422 `VALIDATION_ERROR`）；**连接器对象**（object_type.code=connector）仅允许修改元数据（`name`/`description`/`tags`/`style`/`custom_attributes`/`visibility`/`status`），`geometry`/`local_geometry`/`floor_id`/`professional` 返回 **422 `VALIDATION_ERROR`**（位置/楼层经 10.6 修改）。
- 若对象被他人持锁（8.8）→ `409 LOCK_HELD_BY_OTHER`；自己持锁必须携带匹配的 `X-Lock-Token`。
**200：** 更新后对象（version+1；无实际变化时仅校验版本、不递增版本）。
**409：** `OBJECT_VERSION_CONFLICT`，details 含 `latest_version` 与 `latest_object`（最新对象完整内容）。
**错误：** `GEOMETRY_INVALID`、`ATTRIBUTE_VALIDATION_FAILED`、`SRID_MISMATCH`、`LOCK_HELD_BY_OTHER`。

### 8.5 DELETE /api/v1/objects/{object_id}（edit）→ 204（软删除）

支持 `X-Lock-Token`（锁校验同 8.4）；写 `edit_logs(action=delete)`。

> buildings/spaces/doors 的删除统一走本端点（专业行随对象软删不再可见）；floor 的删除走 9.6。
>
> **引用完整性守卫**（存在依赖时 **422 `VALIDATION_ERROR`**，`details` 为各类依赖计数，须先解除引用）：
> - 任意对象：存在未删除子对象（`parent_id` 指向本对象，如 building_entrance）→ `children`；
> - 建筑：未删除楼层 `floors`、未删除跨层连接器 `connectors`（楼层须先经 9.6 删除）；
> - 空间：未删除门 `doors`（`space_a_id`/`space_b_id`）、同层连接 `connections`；
> - 门、跨层连接器：无入向引用，可直接删除；同层连接走 10.4 删除。

### 8.6 GET /api/v1/objects/{object_id}/history（view）— 版本历史

**200：** `[{ "version": 3, "user_id", "action": "create|update|delete|restore|rollback", "summary": { "changed": ["name"] }, "created_at" }]`（来自 edit_logs，按时间倒序；delete 的 version 为删除前版本）。

### 8.7 POST /api/v1/objects/{object_id}/restore/{version}（edit）— 恢复到指定版本

从 `object_versions` 重放目标版本快照（通用字段 + 几何 + 专业属性）：**生成新版本（当前版本 +1）**，写新快照与 `edit_logs(action=restore, summary.target_version)`。目标版本等于当前版本时幂等返回当前对象。连接器对象（object_type.code=connector）不支持版本恢复（快照不含 connectors 专业数据），返回 **422 `VALIDATION_ERROR`**，请经 10.6 调整。
**响应 200：** 恢复后的对象（新版本号）。**错误：** `NOT_FOUND`（对象或目标版本不存在）、`VALIDATION_ERROR`（快照非法 / 连接器不支持恢复）、`LOCK_HELD_BY_OTHER`。

### 8.8 编辑锁（在线协作）

- `POST /api/v1/objects/{object_id}/lock` → **201：** `{ "lock_token": "lk_…", "expires_in": 300 }`（同一用户重复加锁返回原 token 并刷新租约）
- `PUT /api/v1/objects/{object_id}/lock`（心跳续期，`X-Lock-Token` 头或请求体 `{ "lock_token" }`）→ **200：** `{ "expires_in": 300 }`
- `DELETE /api/v1/objects/{object_id}/lock`（`X-Lock-Token` 头或请求体 `{ "lock_token" }`）→ **204**（锁已过期时幂等 204）
- 他人持锁时 `POST` / 在线写接口（PATCH/DELETE/restore）返回 **409 `LOCK_HELD_BY_OTHER`**，details 含 `holder`（持锁人昵称）与 `remaining_seconds`；自己持锁写入必须携带匹配的 `X-Lock-Token`（缺失/不匹配同返回 409，details.reason=`lock_token_required`）。
- 持锁人才能续期/释放，token 不匹配或锁已失效 → 409 `LOCK_HELD_BY_OTHER`；Redis 不可用 → 503 `RESOURCE_UNAVAILABLE`。
- 写接口可携带 `X-Lock-Token`（详细设计 5.3）；离线同步不持锁。

### 8.9 离线同步

`POST /api/v1/sync/batch`

```json
{ "operations": [
    { "client_op_id": "c-001", "action": "create|update|delete",
      "object_id": "0195…", "base_version": 4, "payload": { … } }
] }
```

- `create`：`payload` 同 8.2 字段并**必须包含 `project_id`**；可选 `object_id`（客户端预生成 UUID，作为新对象 ID；已存在且可见时返回 conflict + server_object）。
- `update`：`object_id` + `base_version`（充当 expected_version）+ `payload`（同 8.4 可变字段子集）。
- `delete`：`object_id` + 可选 `base_version`（不匹配返回 conflict）。
- 幂等：`client_op_id` Redis SETNX 24h 去重；已处理过的直接返回 `duplicate`（failed 操作会释放幂等键，允许修正后用同一 id 重试）。
- 每条操作独立事务：校验/权限失败返回 `failed` + `error: {code, message}`，不影响同批其余操作。

**200：**

```json
{ "results": [
    { "client_op_id": "c-001", "status": "applied", "object_id": "0195…", "new_version": 5 },
    { "client_op_id": "c-002", "status": "conflict",
      "server_object": { …最新对象… } },
    { "client_op_id": "c-003", "status": "duplicate" },
    { "client_op_id": "c-004", "status": "failed",
      "error": { "code": "GEOMETRY_INVALID", "message": "…" } }
] }
```

（幂等与冲突语义见详细设计 5.4。）

> **在线批量管理复用本端点**：批量更新标签/图层、批量删除等"对象批量管理"（概要第三阶段）与离线同步共用同一操作语义（action + base_version），客户端无需区分在线/离线场景。

---

## 9. 建筑与楼层

### 9.1 POST /api/v1/projects/{project_id}/buildings（edit）

请求：`{ "name", "building_type"?, "address"?, "geometry"?: <GeoJSON Polygon/MultiPolygon 或 Point，WGS84>, "description"?, "visibility"?: "private|shared|public" }` → **201：** 建筑对象（`BuildingOut` = 8.1 单对象字段 + `building_id`（= 对象 id）+ `floors: []`；`professional.building` 含 building_type/address）。`geometry` 省略时存空几何占位（响应 `geometry: null`，bbox 不命中），可后续经 8.4 补绘。平台预置类型 `building`/`building_entrance` 自动确保存在（建筑入口为 building_entrance 类型的子对象，走 8.2）。
**错误：** `GEOMETRY_INVALID`、`SRID_MISMATCH`（422）。

### 9.2 GET /api/v1/buildings/{building_id}（view）

**200：** `BuildingOut`（同 9.1）+ `floors[]`（按 `level_index` 升序）：

```json
{ "id", "building_id", "name", "level_index", "plane_size": { "width_m", "height_m", "base_map"?: { "center_x_m", "center_y_m", "width_m", "height_m", "rotation_deg" } } | null,
  "height_m": 4.2 | null, "anchor": { "a", "b", "c", "d", "e", "f" },
  "base_attachment_id": null, "version": 1, "created_at", "updated_at" }
```

`plane_size.base_map` 为可选底图校准摆放：`center_x_m/center_y_m` 为底图中心在楼层本地坐标（米），`width_m/height_m` 为底图宽高（米，决定比例），`rotation_deg` 为逆时针旋转角（默认 0，范围 -360~360）。尚未校准的楼层可省略。

权限：项目 view；不可见 403。

### 9.3 POST /api/v1/buildings/{building_id}/floors（edit）

请求：`{ "name": "B1", "level_index": -1, "plane_size"?: { "width_m": 80, "height_m": 60 }, "height_m"?, "anchor"?: <控制点对或仿射> }` → **201：** 楼层（结构同 9.2 floors[]）。`level_index` 范围 -100..1000；`anchor` 省略时默认恒等仿射 `{a:1,b:0,c:0,d:0,e:1,f:0}`（未锚定前对象派生几何不具备真实地理坐标）。
**错误：** `LEVEL_INDEX_DUPLICATED`（409，同建筑同序号）、`VALIDATION_ERROR`（422，锚定参数非法）。

### 9.4 PATCH /api/v1/floors/{floor_id}（edit）

请求：`{ "name?", "level_index?", "plane_size?", "height_m?", "base_attachment_id?", "expected_version" }`（base_attachment_id 绑定参考底图，附件须先经第 14 章上传确认，不存在 404；plane_size 可携带 `base_map` 保存底图校准摆放，结构见 9.2，`width_m/height_m` 必填且 >0，未知/非法字段 422）。
**200：** 更新后楼层（version+1）。`level_index` 变更同步改写引用该层的连接器 `floor_ids` / `positions`。
**错误：** `OBJECT_VERSION_CONFLICT`（409，details.latest_version）、`LEVEL_INDEX_DUPLICATED`（409）、`NOT_FOUND`（404）。

### 9.5 PUT /api/v1/floors/{floor_id}/anchor — 设置/更新锚定（edit）

请求二选一：

```json
{ "control_points": [ { "local": {"x": 10, "y": 20}, "global": {"lat": 31.2, "lng": 121.4} }, …≥2 ] }
```

或直接给仿射参数 `{ "affine": { "a": 1.0, "b": 0, "c": 121.4, "d": 0, "e": 1.0, "f": 31.2 } }`（映射 `lng = a*x + b*y + c`，`lat = d*x + e*y + f`）。
服务端拟合后固化仿射参数写入 `floors.anchor` 并使 `floors.version` +1；随后异步重算该层全部对象的派生 WGS84 geom（不改对象 version）。
**202：** `{ "task_id": "…" }`；任务状态存 Redis `gz:{env}:task:pub:{task_id}`（TTL 24h）：`{ "status": "queued|done|failed", "result": { "updated": n } }`（详细设计 4.4 / 4.6）。
**错误：** `VALIDATION_ERROR`（422，两者同时给/都未给、控制点不足 2 个、共线或参数非法）。

### 9.6 DELETE /api/v1/floors/{floor_id}（edit，空楼层）→ 204

空楼层 = 无未删除对象、无同层连接、无未删除跨层连接器引用该层；否则 **422 `VALIDATION_ERROR`**（details: `objects` / `connections` / `connectors`）。
逻辑删除；已删楼层的 `level_index` 移入墓碑区间（≤ -1000），原序号可被重建楼层再次使用。

---

## 10. 室内空间、门与连接器

### 10.1 POST /api/v1/floors/{floor_id}/spaces（edit）

请求：`{ "name", "space_type": "room|corridor|shop|public_area（建议值，可扩展）", "local_geometry": <GeoJSON Polygon/MultiPolygon, 楼层本地坐标> }` → **201：** 8.1 单对象（室内对象 `geometry=null`、`local_geometry` 为本地坐标；`professional.space = { floor_id, space_type, area_m2 }`，面积由本地多边形自动计算，服务端派生 WGS84 geom）。
**错误：** `GEOMETRY_INVALID`、`VALIDATION_ERROR`（422）、`NOT_FOUND`（404 楼层不存在）。

> **自定义室内区域**（设备区、消防分区等）走 **8.2 通用对象创建**：自定义 object_type（geometry_kind=polygon）+ `floor_id` + `local_geometry`，不经本端点；默认不参与导航。

### 10.2 PATCH /api/v1/spaces/{space_id}（edit）：`{ "name?", "space_type?", "local_geometry?", "expected_version" }`

**200：** 更新后对象（8.1 格式，version+1）。可携带 `X-Lock-Token`（8.8）。**错误：** `OBJECT_VERSION_CONFLICT`（409）、`GEOMETRY_INVALID`（422）、`NOT_FOUND`（404 空间不存在）。

### 10.3 POST /api/v1/floors/{floor_id}/doors（edit）

请求：`{ "name"?, "local_geometry": <Point, 楼层本地坐标>, "space_a_id"?, "space_b_id"?, "is_entrance"?, "opening_status"? }` → **201：** 8.1 单对象（`professional.door = { floor_id, space_a_id, space_b_id, is_entrance, opening_status }`）。`name` 省略时 is_entrance=true 取“入口”，否则取“门”。`space_a_id/space_b_id` 必须属于该楼层（可为空表示通向室外/电梯厅），跨层或同一空间 → 422 `VALIDATION_ERROR`。

### 10.4 POST /api/v1/floors/{floor_id}/connections — 同层连接（edit）

请求：`{ "space_a_id", "space_b_id", "connection_type"?: "walkable|passage", "is_open"? }` → **201：** `{ "id", "floor_id", "space_a_id", "space_b_id", "connection_type", "is_open" }`。
**错误：** `CONNECTION_CROSS_FLOOR`（422，两端须同层——详细设计 3.3.3）、`VALIDATION_ERROR`（422，两端为同一空间或该连接已存在）、`NOT_FOUND`（404，空间不存在）。

同层连接的读取与维护：

- `GET /api/v1/floors/{floor_id}/connections`（view）→ 该层连接列表 `[{ "id", "floor_id", "space_a_id", "space_b_id", "connection_type", "is_open" }]`
- `PATCH /api/v1/connections/{connection_id}`（edit）：`{ "is_open" }` → **200**（无版本字段）
- `DELETE /api/v1/connections/{connection_id}`（edit）→ **204**

### 10.5 POST /api/v1/buildings/{building_id}/connectors — 跨层连接器（edit）

```json
{
  "name": "东侧电梯",
  "connector_type": "elevator",
  "floor_ids": [-1, 1, 2],
  "positions": [ { "level_index": -1, "x": 12, "y": 8 }, { "level_index": 1, "x": 12, "y": 8 }, { "level_index": 2, "x": 12, "y": 8 } ],
  "bidirectional": true, "is_open": true, "accessible": true,
  "access_restriction": null, "verified_status": "unverified"
}
```

**201：** connector 对象：

```json
{ "id": "0195…", "building_id": "0194…", "name": "电梯", "connector_type": "elevator",
  "floor_ids": [-1, 1, 2], "positions": [ … ],
  "from_pos": { "level_index": -1, "x": 12, "y": 8 }, "to_pos": { "level_index": 2, "x": 12, "y": 8 },
  "bidirectional": true, "is_open": true, "accessible": true, "access_restriction": null,
  "verified_status": "unverified", "version": 1 }
```

`id` 即 map_objects.id（`name` 省略时按类型取名：楼梯/电梯/扶梯/坡道）；连接器对象几何 = 首个落点经其楼层锚定派生的 WGS84 点；`positions` 完整落点存 connectors.positions，`from_pos`/`to_pos` 为首/末落点镜像。
**错误：** `CONNECTOR_FLOOR_MISSING`（422，positions 与 floor_ids 集合不一致、或楼层不存在，details: position_levels / missing_levels）、`VALIDATION_ERROR`（422，少于 2 层或 floor_ids 重复）。

### 10.6 PATCH /api/v1/connectors/{connector_id}（edit）

可改：`name?` / `connector_type?` / `bidirectional?` / `is_open?` / `accessible?` / `access_restriction?` / `verified_status?` / `positions?` / `floor_ids?`，必带 `expected_version`（复用 map_objects.version）。
`floor_ids`/`positions` 任一变化时按 10.5 规则重新校验并重算派生点几何。**200：** 更新后 connector（version+1）。**错误：** `OBJECT_VERSION_CONFLICT`（409）、`CONNECTOR_FLOOR_MISSING`（422）、`NOT_FOUND`（404）。

### 10.7 GET /api/v1/buildings/{building_id}/connectors — 连接器列表（view）

- 权限跟随建筑对象 view（项目成员、显式 ACL 或公开已发布建筑可读）。
- 返回该建筑下未软删对象的连接器数组，按 `name`、`id` 升序；元素为 10.5 的 ConnectorOut 结构（含 `floor_ids`、`positions`、`from_pos`、`to_pos`、开关与核验字段、`version`）。

**200：**

```json
[ { "id": "0195…", "building_id": "0194…", "name": "东侧电梯", "connector_type": "elevator",
  "floor_ids": [-1, 1, 2], "positions": [ … ], "from_pos": { … }, "to_pos": { … },
  "bidirectional": true, "is_open": true, "accessible": true,
  "access_restriction": null, "verified_status": "unverified", "version": 1 } ]
```

**错误：** `NOT_FOUND`（404，建筑不存在）、`FORBIDDEN`（403，无权查看建筑）。

---

## 11. 搜索

### 11.1 GET /api/v1/search（view，权限过滤在 SQL 层）

| 参数 | 说明 |
|---|---|
| q | 关键词（最长 128；名称 pg_trgm 相似/模糊匹配 + 标签模糊匹配） |
| scope | mine / workspace / public（默认 mine+workspace；可逗号组合如 `mine,public`） |
| type | 对象类型 code |
| bbox | 空间过滤 `minLng,minLat,maxLng,maxLat`（WGS84） |
| attrs | 自定义字段过滤 `key:op:value`，可重复传参（最多 20 个），算子见下 |
| page / page_size | 分页（page_size ≤ 100） |

**范围语义（SQL 层过滤，软删项目/对象不返回）：**
- `mine`：我创建的对象（owner_id = 我）；
- `workspace`：我可访问项目（我所属工作空间内、我创建或经项目 ACL 授权）内的对象，以及对我/我所属空间/公开显式授权的对象、区域、图层；
- `public`：`visibility=public` 且 `status=published` 的对象（含他人项目）。

**attrs 过滤：** `key:op:value`（按前两个冒号切分，值内可含冒号，如 ISO 时间）；键须匹配 `^[a-z][a-z0-9_]{0,31}$`：
- `eq`：相等（数值按数值比较；`enum_multi` 数组包含该值即命中）
- `in`：`key:in:a,b,c`（字符串/数值相等，或 `enum_multi` 包含任一值）
- `like`：文本模糊匹配
- `gt` / `lt` / `gte` / `lte`：过滤值为数值时仅匹配 number 字段并按数值比较，否则按文本字典序比较（如 ISO 日期时间）
- `between`：闭区间 `key:between:低值,高值`
- 未定义/未赋值字段不命中；非法格式、未知算子、上下界倒置返回 422 `VALIDATION_ERROR`。

**200：**

```json
{ "items": [ { "id", "name", "object_type": "farm_plot",
  "context": { "project": "我的村庄", "region": "东区", "building": null, "floor": null },
  "geometry": { … }, "score": 0.87 } ], "page": 1, "page_size": 20, "total": 8 }
```
- `object_type` 为对象类型 code；`geometry` 为 WGS84 GeoJSON（室内对象为锚定派生几何；无几何为 null）；`context.region/building/floor` 在被软删时可能为 null。
- `score`：有 q 时为名称/标签 pg_trgm 相似度最大值（0~1），无 q 时为 1.0；有 q 按 score 降序、否则按 updated_at 降序。

**错误：** `VALIDATION_ERROR`（scope/bbox/attrs/page 非法）、`UNAUTHORIZED`。

---

## 12. 导航

### 12.1 POST /api/v1/navigation/plan（view）

```json
{
  "origin": { "kind": "object", "object_id": "0195…" },
  "destination": { "kind": "coord", "lat": 31.2, "lng": 121.4 },
  "travel_mode": "foot",
  "accessible_only": false
}
```

`origin` / `destination` 支持三种端点（`kind` 可省略，按字段推断）：
- `{ "kind": "object", "object_id": "…" }`：室外对象或室内 Space/Door/其他室内对象（需对该对象有 view 权限）；
- `{ "kind": "coord", "lat": 31.2, "lng": 121.4 }`：WGS84 坐标；
- `{ "kind": "floor", "floor_id": "…", "x": 1.0, "y": 2.0 }`：楼层本地米制坐标（需对该楼层所属建筑有 view 权限）。

**200：**

```json
{
  "distance_m": 512.4,
  "steps": [
    { "kind": "outdoor", "geometry": { "type": "LineString", "coordinates": [[lng, lat], …] } },
    { "kind": "connector", "connector_type": "elevator", "from_level": 1, "to_level": 3 },
    { "kind": "indoor", "floor_id": "0197…", "local_geometry": { "type": "LineString", "coordinates": [[x, y], …] } }
  ],
  "warnings": [ "部分道路未经核实" ]
}
```
- `steps` 按行进方向合并连续同楼层室内段 / 同室外段；`outdoor` 为 WGS84 LineString，`indoor` 为该楼层本地坐标 LineString，`connector` 的 `from_level/to_level` 与行进方向一致。
- `distance_m` 为各段成本之和（米，保留 1 位小数）：室内外默认距离；连接器竖向高差系数 楼梯 1.5 / 坡道 1.25 / 扶梯 1.1 / 电梯 1.0。
- 规划规则：同层经 `connections`（is_open）与 `doors`（opening_status ≠ closed）通行；跨层仅经 `connectors`（is_open；`bidirectional=false` 按 positions 顺序单向）；`accessible_only=true` 仅使用 `accessible=true` 的连接器；`travel_mode=vehicle` 仅使用 `access_mode` 为 vehicle/both（或未设置）的道路及 elevator/ramp 连接器；仅 `verified_status` 非 unverified 或 `status=published` 的道路参与默认规划（存在被排除的未核实道路时返回 `warnings`）；室外端点/建筑入口吸附 500m 内最近道路点（落在道路内部按单行方向拆边）；`is_entrance=true` 且未关闭的门经楼层锚定投影为 WGS84 衔接室内外；室内自定义对象/楼层坐标接入同层最近节点。
- 规划成功自动写入一条导航历史（请求快照 + `result_summary: {distance_m, step_count}`；写失败不阻塞响应）。

**错误：** `ROUTE_NOT_FOUND`（404，无可行路径或无路可依）、`ROUTE_NO_ACCESSIBLE_PATH`（422，`accessible_only=true` 存在普通路径但无无障碍路径）、`VALIDATION_ERROR`（端点格式非法）、`FORBIDDEN`（无权访问端点对象/建筑）。规划语义（图构建/成本/失效）见详细设计 4.5 与差异登记 #15。

### 12.2 用户手绘路线：GET/POST /api/v1/projects/{project_id}/routes；PATCH/DELETE /api/v1/routes/{route_id}

- `GET`（项目 view）：返回项目未删除路线数组（按 created_at 降序），元素为 **RouteOut**：`{ "id", "project_id", "name", "travel_mode", "points": [{"lat","lng","floor_id"?}], "is_navigable": false, "created_by", "created_at", "updated_at" }`。
- `POST`（项目 edit）→ **201 RouteOut**：`{ "name", "travel_mode": "foot|vehicle", "points": [{"lat","lng","floor_id"?}] }`；`points` 2~5000 个点，`floor_id` 若提供须为该项目的未删除楼层。
- `PATCH`（项目 edit）：可改 `name` / `travel_mode` / `points`（任选，结构同 POST）→ 200 RouteOut；`is_navigable` 恒为 false 由服务端控制（请求中携带忽略）。
- `DELETE`（项目 edit）→ **204**（软删）；再次操作 404。

**错误：** `NOT_FOUND`、`FORBIDDEN`、`VALIDATION_ERROR`。

### 12.3 GET /api/v1/navigation/history（认证，分页）— 我的导航记录

查询：`page` / `page_size`（≤100）。

**200：** `{ "items": [ { "id", "request": { "origin", "destination", "travel_mode", "accessible_only" }, "result_summary": { "distance_m": 512.4, "step_count": 3 }, "created_at" } ], "page", "page_size", "total" }`，按 created_at 降序。每次 12.1 规划成功自动落一条记录（详细设计 4.5）。

### 12.4 DELETE /api/v1/navigation/history/{history_id}（本人）→ 204

- 不存在 404 `NOT_FOUND`；尝试删除他人记录 403 `FORBIDDEN`。

---

## 13. 收藏

- `GET /api/v1/favorites?target_type=&page=&page_size=`（分页信封）：`items[] = { "target_type", "target_id", "created_at", "summary": {…}|null }`，按 created_at 降序。`target_type` 可选 `object/route/region`（非法值 422）。`summary` 目标摘要：object → `{id,name,project_id,floor_id}`；route → `{id,name,travel_mode,project_id}`；region → `{id,name,project_id}`；目标已删除或当前用户已无权访问时为 null（收藏保留且计入 total）。
- `POST /api/v1/favorites`：`{ "target_type": "object|route|region", "target_id": "…" }` → **201** 新建 / 重复收藏幂等返回 **200**（同一记录）。目标不存在 404 `NOT_FOUND`；无权查看目标 403 `FORBIDDEN`。
- `DELETE /api/v1/favorites/{target_type}/{target_id}` → **204**（幂等：未收藏也返回 204；仅删除当前用户自己的收藏；非法 target_type 422）。

---

## 14. 附件（RustFS 直传直下）

### 14.1 POST /api/v1/attachments/presign — 申请上传（认证）

请求：`{ "kind": "image|file|floor_plan", "filename", "mime", "size_bytes" }`
- `filename`：≤255 字符，去首尾空白；禁止路径分隔符（`/`、`\`）、控制字符、`.`、`..`。
- `mime`：去参数并转小写后比对白名单：`image/jpeg`、`image/png`、`image/webp`、`application/pdf`、`application/geo+json`、`application/gpx+xml`。
- `size_bytes`：1 ~ 20MB（20971520）。
- 服务端生成 `file_key = attachments/{yyyy}/{attachment_id}/{filename}` 并写入附件元数据（未确认也可稍后 confirm）。

**201：** `{ "attachment_id": "0198…", "upload_url": "https://files…/…X-Amz-Signature=…", "expires_in": 900 }`
`upload_url` 为 S3 预签名 PUT URL（15 分钟有效，客户端直传对象存储）。

**错误：** `MIME_NOT_ALLOWED`（415，details 含 allowed）、`FILE_TOO_LARGE`（413，>20MB，details 含 max_bytes/size_bytes）、`VALIDATION_ERROR`（422）、`RESOURCE_UNAVAILABLE`（503，预签名失败且不落元数据）。

### 14.2 POST /api/v1/attachments/{attachment_id}/confirm — 确认上传（认证）

- 仅附件属主可确认（他人 403 `FORBIDDEN`）；附件不存在 404 `NOT_FOUND`。
- 服务端 HEAD 对象存储校验对象存在且大小等于声明 `size_bytes`；对象不存在或大小不一致 → 404 `UPLOAD_NOT_FOUND`（大小不符时 `details: {expected, actual}`）。
- 重复确认幂等。

**200：** 附件元数据 `{ "id", "kind", "filename", "mime", "size_bytes", "width", "height", "checksum", "created_at" }`（不暴露 `file_key`）。

**错误：** `NOT_FOUND`、`FORBIDDEN`、`UPLOAD_NOT_FOUND`、`RESOURCE_UNAVAILABLE`（对象存储 HEAD 失败 503）。

### 14.3 GET /api/v1/attachments/{attachment_id}/url — 获取下载 URL（view 权限）

**200：** `{ "download_url": "…", "expires_in": 600 }`（10 分钟有效预签名 GET URL）。

权限（view）：属主始终允许；非属主仅当附件被某资源引用且当前用户对该资源有 view 权限（详细设计 5.7）：
- 楼层参考底图（`floors.base_attachment_id`）→ 该楼层所属建筑对象可 view；
- 对象自定义字段（image/file 等）值包含附件 ID → 该对象可 view。
否则 403 `FORBIDDEN`；附件不存在/已删除 404 `NOT_FOUND`；对象存储预签名失败 503 `RESOURCE_UNAVAILABLE`。

---

## 15. 数据导入导出（异步任务）

所有任务状态写入 Redis（key `gz:{env}:task:pub:{task_id}`，TTL 24h），通过 15.3 查询；仅任务发起者可查询。导出产物存放对象存储，15.3 每次查询时现签 10 分钟下载 URL。

### 15.1 POST /api/v1/projects/{project_id}/exports（edit）

请求：`{ "format": "geojson|gpx"（默认 geojson）, "include": ["objects","floors","connectors"]（省略/空=全选）, "region_id"? }` → **202：** `{ "task_id": "…" }`。

- `region_id`：按区域导出——导出该区域及其子孙区域内（`region_id` 命中）或与区域几何相交的对象；相关楼层/连接器随之导出。
- `include`：`objects`（对象 Feature）、`floors`（导出对象中建筑下的楼层）、`connectors`（相关跨层连接器）；未选中的段不出现在导出文件中。
- **GeoJSON 产物**（`download_url` 返回 UTF-8 JSON）：

```json
{
  "type": "FeatureCollection",
  "geozone_export": "1.0",
  "metadata": { "project_id", "project_name", "exported_at", "format": "geojson",
                "include": ["objects","floors","connectors"], "region_id": null,
                "counts": { "objects": 7, "floors": 2, "connectors": 1, "attachments": 1 } },
  "features": [ { "type": "Feature", "id": "对象ID", "geometry": { GeoJSON WGS84|null },
                  "properties": { "object_type": "code", "name", "description", "layer_id", "region_id",
                                  "parent_id", "floor_id", "tags", "style", "custom_attributes",
                                  "visibility", "status", "version", "owner_id", "created_at", "updated_at",
                                  "local_geometry": { GeoJSON 米制|null }, "professional": { … }|null } } ],
  "object_types": [ { "code", "name", "icon", "geometry_kind", "is_system", "attributes": [ … ] } ],
  "layers": [ { "id", "name", "order_index", "default_visible", "style" } ],
  "floors": [ { "id", "building_id", "name", "level_index", "plane_size", "height_m", "anchor", "base_attachment_id", "version", "created_at", "updated_at" } ],
  "connectors": [ { "object_id", "building_id", "name", "connector_type", "floor_ids", "positions", "from_pos", "to_pos",
                    "bidirectional", "is_open", "accessible", "access_restriction", "verified_status" } ],
  "attachments": [ { "id", "kind", "filename", "mime", "size_bytes", "width", "height", "checksum", "created_at" } ]
}
```
  - 室内对象 `geometry` 为锚定派生 WGS84 几何，`local_geometry` 为编辑真值；`floors`/`connectors` 段仅在对应 `include` 时出现。
  - `attachments` 为附件清单（被导出对象的自定义字段/楼层底图引用的现存附件元数据；文件不随导出包传输，下载用 14.3）。
- **GPX 产物**（`format=gpx`，GPX 1.1）：仅点（`<wpt>`）与线（`<trk>`），面及其他几何跳过，不导出 floors/connectors 段；`result.objects` 为实际写入的 wpt+trk 数。
- **错误：** 项目/区域不存在 404；`format`/`include` 非法 422 `VALIDATION_ERROR`；权限不足 403。任务失败（如对象存储不可用）→ `status=failed` + `error`。

### 15.2 POST /api/v1/projects/{project_id}/imports（edit）

请求：`{ "format": "geojson", "attachment_id": "0198…" }` → **202：** `{ "task_id": "…" }`（BackgroundTasks，语义与降级见详细设计 4.6）。

- 仅支持本服务 15.1 导出的 `geojson`；`attachment_id` 必须为当前用户自己的附件（他人附件 403 `FORBIDDEN`；不存在 404 `NOT_FOUND`；格式非法 422 `VALIDATION_ERROR`）。
- 导入语义（以新增方式写入目标项目，不覆盖已有对象）：
  - 对象统一生成新 ID；`parent_id`、室内 `floor_id`、门引用的空间 ID 在本批次内按旧 ID 重映射；`layer_id` 按图层 `name` 匹配目标项目已有图层，不存在则创建；`region_id` 仅当目标项目存在同 ID 区域时保留，否则置空；
  - 对象类型按 `code` 解析：平台预置类型（building/space/door/connector）> 目标项目已有类型 > 全局平台类型 > 按导出包 `object_types` 定义在目标项目创建（含字段定义）；
  - 楼层按 `floors` 段为已导入建筑创建（新 ID；`base_attachment_id` 置空）；连接器按 `connectors` 段重建（建筑/楼层序号重映射）；附件文件不传输；
  - 逐条容错：单条对象/楼层/连接器失败计入结果 `errors`（最多返回 100 条，`errors_count` 为总数），其余继续导入；顶层非 JSON/非导出包/附件文件不存在 → 任务 `failed` 且 `error` 说明原因。

### 15.3 GET /api/v1/tasks/{task_id}（发起者）

**200：** `{ "task_id", "kind": "export|import|floor_reanchor", "status": "pending|running|done|failed", "progress": 0~100, "result": {…}|null, "error": null|string }`

- 仅任务发起者可查询；不存在或非发起者统一 404 `TASK_NOT_FOUND`；任务状态保留 24h。
- 导出完成 `result`：`{ "download_url", "expires_in": 600, "format", "bytes", "objects", "floors", "connectors", "attachments" }`（`download_url` 每次查询现签，10 分钟有效；签发失败 503 `RESOURCE_UNAVAILABLE`）。
- 导入完成 `result`：`{ "objects", "floors", "connectors", "object_types_created", "layers_created", "errors": [{…}], "errors_count" }`。
- 失败时 `result=null`、`error` 为可读原因；9.5 楼层锚定任务同样通过本接口查询（`kind=floor_reanchor`，`result={"updated": n}`）。

> 导出边界遵循概要设计 7：GeoJSON 基础格式 + 平台扩展结构（floors/connectors 单独 JSON 段）；GPX 仅点与线。

---

## 16. 分享与权限

ACL 存储于 `permissions` 多态表，管理权限沿用详细设计 7.2 判定（显式 ACL → project → workspace 角色；创建者/owner 具备 manage）。授权与撤销立即生效（权限判定实时查库）。

### 16.1 GET /api/v1/resources/{resource_type}/{resource_id}/permissions（manage）

resource_type：project/region/layer/object。**200：** ACL 列表（按 created_at 升序）：

```json
[ { "id": "0198…", "resource_type": "project", "resource_id": "0197…",
  "grantee_type": "user", "grantee_id": "0196…", "grantee_name": "张三",
  "level": "view", "created_by": "0195…", "created_at": "2026-12-22T03:00:00Z" } ]
```

`grantee_name`：user 为昵称、workspace 为空间名、public 为 null。**错误：** 资源不存在 `NOT_FOUND`（404）、无 manage `FORBIDDEN`（403）。

### 16.2 POST /api/v1/resources/{resource_type}/{resource_id}/permissions（manage）

请求：`{ "grantee_type": "user|workspace|public", "grantee_id"?, "level": "view|edit|manage" }`
- `grantee_type=user/workspace` 时 `grantee_id` 必填且目标须存在（软删用户视作不存在）；`public` 时禁止携带 `grantee_id`。
- 同一资源 + grantee + level 重复授权返回 409 `PERMISSION_REDUNDANT`；同一 grantee 可追加不同 level，权限判定取最高级别。

**201：** 单条 ACL（字段同 16.1 列表项）。
**错误：** `PERMISSION_REDUNDANT`（409）、`GRANTEE_NOT_FOUND`（404）、参数校验失败 422 `VALIDATION_ERROR`。

### 16.3 DELETE /api/v1/permissions/{permission_id}（manage）→ 204

**错误：** 权限记录不存在 `NOT_FOUND`（404）、所属资源不存在 404、无 manage `FORBIDDEN`（403）。

---

## 17. 公共贡献与审核

贡献快照 `payload` 可携带对象字段（`name/description/geometry/local_geometry/floor_id/layer_id/region_id/parent_id/tags/style/custom_attributes/professional`）；`visibility/status/owner_id/version/id/project_id/object_type_id` 等平台管理字段即使出现也会被忽略，发布时强制 `visibility=public`、`status=published`。审核员由环境变量 `REVIEWER_USERNAMES`（逗号分隔 username）指定。

`ContributionOut` 字段：`id / user_id / contribution_type / payload / target_object_id / status / reject_reason / submitted_at / reviewed_at / reviewed_by / created_at / updated_at / published_object_id`（`published_object_id` 仅审核通过响应返回，其余为 null）。

### 17.1 POST /api/v1/contributions — 提交贡献（认证）

请求：`{ "contribution_type": "add|modify|fix", "payload": { <对象快照> }, "target_object_id"? }`
- `add`：payload 必须含 `project_id`、`object_type_id`、`name` 与 `geometry`（或室内 `local_geometry`），且不得指定 `target_object_id`。
- `modify|fix`：必须指定 `target_object_id`（目标对象须存在），payload 至少包含 1 个可更新字段。

**201：** `ContributionOut`（status=draft）。
**错误：** 快照校验失败 422 `VALIDATION_ERROR`；项目/对象类型/目标对象不存在 404 `NOT_FOUND`。

### 17.2 POST /api/v1/contributions/{id}/submit（本人）→ 200（draft→submitted）

非本人 403 `FORBIDDEN`；非 draft 状态 409 `CONTRIBUTION_STATUS_INVALID`；响应 `ContributionOut`。

### 17.3 POST /api/v1/contributions/{id}/withdraw（本人，submitted→draft）→ 200

清空 `submitted_at`；非本人 403；非 submitted 状态 409 `CONTRIBUTION_STATUS_INVALID`。

### 17.4 GET /api/v1/contributions?status=&page=&page_size=

**200：** `Page[ContributionOut]`。审核员可见全部贡献，其他用户仅见本人贡献；非法 `status` 422。

### 17.5 POST /api/v1/contributions/{id}/review（reviewer）

请求：`{ "decision": "approve|reject", "comment"?（≤255 字符） }` → **200** `ContributionOut`。
- 仅审核员可调用（否则 403 `FORBIDDEN`）；仅 `submitted` 状态可审核（否则 409 `CONTRIBUTION_STATUS_INVALID`）。
- approve：写入公共地图（add 在目标项目新建对象、owner=审核员；modify/fix 更新目标对象；均强制 `visibility=public`、`status=published`），生成项目级 `map_version`（source=publish，manifest 为最新 published 对象集），写 `reviews` 记录；响应带 `published_object_id`。
- reject：记录 `reject_reason=comment`，对象不变。

**错误：** `CONTRIBUTION_STATUS_INVALID`（409，非法状态迁移，状态机见详细设计 5.5）。

---

## 18. 系统接口

| 端点 | 说明 |
|---|---|
| GET /healthz | 存活探针（无依赖检查），200 固定体 |
| GET /readyz | 就绪探针：db/redis/storage 探活，失败 503（部署摘流依据） |
| GET /api/v1/version | `{ "version": "1.0.0", "commit": "…", "env": "prod" }` |

---

## 附录 A. 错误码总表

| 错误码 | HTTP | 场景 |
|---|---|---|
| INVALID_CREDENTIALS | 401 | 登录失败 |
| ACCOUNT_LOCKED | 423 | 连续失败锁定 |
| REFRESH_TOKEN_INVALID / REUSED | 401 | 刷新失败/重放 |
| USERNAME_TAKEN / EMAIL_TAKEN | 409 | 注册冲突 |
| PASSWORD_TOO_WEAK | 422 | 密码策略 |
| OBJECT_VERSION_CONFLICT | 409 | 乐观锁冲突 |
| LOCK_HELD_BY_OTHER | 409 | 编辑锁竞争 |
| GEOMETRY_INVALID | 422 | 几何校验失败 |
| SRID_MISMATCH | 422 | 坐标空间混用 |
| ATTRIBUTE_VALIDATION_FAILED | 422 | 自定义字段校验 |
| LEVEL_INDEX_DUPLICATED | 409 | 楼层序号重复 |
| CONNECTION_CROSS_FLOOR | 422 | 同层连接跨层 |
| CONNECTOR_FLOOR_MISSING | 422 | 连接器楼层不一致 |
| ROUTE_NOT_FOUND / ROUTE_NO_ACCESSIBLE_PATH | 404/422 | 规划失败 |
| MIME_NOT_ALLOWED / FILE_TOO_LARGE | 415/413 | 附件 |
| UPLOAD_NOT_FOUND | 404 | 确认时对象不存在 |
| TASK_NOT_FOUND | 404 | 任务 |
| PERMISSION_REDUNDANT / GRANTEE_NOT_FOUND | 409/404 | ACL |
| CONTRIBUTION_STATUS_INVALID | 409 | 状态机非法迁移 |
| RATE_LIMITED | 429 | 限流 |
| RESOURCE_UNAVAILABLE | 503 | Redis/对象存储不可用（锁、限流等明确报错） |

## 附录 B. 枚举字典

| 域 | 值 |
|---|---|
| visibility | private / shared / public |
| object status | draft / pending_review / published / archived |
| field_type | text/number/datetime/enum_single/enum_multi/bool/image/file/phone/relation/longtext |
| geometry_kind | point / line / polygon / any |
| space_type | room / corridor / shop / public_area（基础导航空间分类，建议值可扩展；自定义室内区域用自定义 object_type，见 8.2/10.1） |
| connector_type | stairs / elevator / escalator / ramp |
| direction | two_way / one_way_forward / one_way_backward |
| contribution status | draft / submitted / rejected / published / withdrawn |
| contribution_type | add / modify / fix |
| permission level | view / edit / manage |
| workspace role | owner / editor / viewer |
| attrs 过滤算子 | eq / in / like / gt / lt / gte / lte / between |
| opening_status | unknown / open / restricted / closed |

---

**覆盖性说明：** 18 组接口与详细设计 4.3 模块清单一一对应；道路/建筑/空间/门的专业属性经 8.x 的 `professional` 子对象读写，connectors 走 10.5/10.6 专门接口；对象历史与恢复的数据基础为详细设计的 object_versions 表。
