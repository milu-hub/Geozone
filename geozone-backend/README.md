# GEOZONE 后端（geozone-backend）

GEOZONE（精域）空间地图与导航平台后端。设计与契约以仓库上层文档为准：

- 概要设计：`../GEOZONE_产品与技术方案整合文档.md`（唯一真源）
- 详细设计：`../GEOZONE_详细设计.md`
- 接口文档：`../GEOZONE_接口文档.md`
- 开发规范：`../AGENTS.md`

技术栈：Python 3.14 + FastAPI + SQLAlchemy 2.0 + PostgreSQL 16/PostGIS 3.4 + Redis 7.2 + RustFS（S3 兼容对象存储）+ Caddy，Docker Compose 部署。

## 快速开始（Docker，推荐）

```bash
# 1) 准备环境变量（按需修改占位密码/密钥）
cp .env.example .env

# 2) 启动开发环境（dev override 自动生效：api 热重载、db/redis/storage 暴露本机端口）
docker compose up -d --build

# 3) 验证
curl http://localhost:8000/healthz
curl http://localhost:8000/api/v1/version
```

- 开发时直连 API：`http://localhost:8000`（/docs 仅在 dev 开放）
- 数据库迁移（在 api 容器内执行，发布步骤独立跑）：`docker compose exec api alembic upgrade head`

## 本地开发（不用容器运行 API）

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
# 国内网络如直连 PyPI 较慢，可追加镜像源：-i https://mirrors.cloud.tencent.com/pypi/simple
docker compose up -d db redis storage                # 只起依赖
uvicorn app.main:app --reload --port 8000
```

要求本机 Python 3.14。

## 公共贡献审核员

环境变量 `REVIEWER_USERNAMES`（逗号分隔 username，默认空；compose 已注入 api）：仅这些账号可调用 `POST /api/v1/contributions/{id}/review` 并查看全部贡献；其他用户只能查看/提交/撤回自己的贡献。

## 测试与质量

```bash
ruff check .
mypy app
pytest
```

无本机 Python 3.14 时，用容器跑：

```bash
docker run --rm -v "$(pwd):/app" -w /app python:3.14-slim \
  sh -c "pip install -q -r requirements-dev.txt && ruff check . && pytest"
```

## 发布前快照（迁移前必做）

线上执行 `alembic upgrade head` 前，先用 `docker/pre_release_snapshot.sh` 生成迁移前快照（PostgreSQL 全库 + RustFS 数据目录 + 校验和 + 恢复演练）：

```bash
# 1) 迁移前快照（线上建议指定独立备份目录；默认 <仓库根>/backups）
BACKUP_DIR=/var/backups/geozone geozone-backend/docker/pre_release_snapshot.sh

# 2) 应用迁移（发布步骤，独立执行；用一次性容器运行迁移）
cd geozone-backend
docker compose --env-file .env run --rm --no-deps api alembic upgrade head

# 3) 启动/滚动更新并等待 healthy
docker compose --env-file .env up -d --wait
```

- 产物：`$BACKUP_DIR/pre_release/<UTC 时间戳>/`
  - `geozone_<TS>.dump`（`pg_dump -Fc` 全库备份）
  - `rustfs_<TS>.tar.gz`（RustFS 容器 `/data` 数据目录归档）
  - `SHA256SUMS`（以上两份文件的校验和，`sha256sum -c SHA256SUMS` 自校验）
  - `manifest.txt`（git 分支/commit、迁移前 `alembic` revision、compose 镜像、恢复演练结果）
  - `$BACKUP_DIR/pre_release/LATEST` 记录最近一次成功快照的时间戳
- 恢复演练：默认创建临时库 `geozone_restore_check_<ts>`，执行 `pg_restore --exit-on-error` 并比对 public 表数量与 alembic revision 后删除临时库；`--skip-restore-drill` 可跳过（仅紧急情况，不推荐）。
- 失败语义：任一步失败非零退出并写 `FAILED` 标记，不更新 `LATEST`；成功会清理容器内 `/tmp` 临时文件。发布前快照不参与每日备份自动清理，按需手工清理。
- 环境变量：`BACKUP_DIR`（默认 `<仓库根>/backups`）、`ENV_FILE`（默认 `geozone-backend/.env`）、`KEEP_RESTORE_CHECK_DB=1`（保留演练临时库排障）。
- 数据回滚（先停写，确认目标环境后执行）：

```bash
cd geozone-backend
SNAP=../backups/pre_release/<TS>   # 或 $BACKUP_DIR/pre_release/<TS>
docker compose --env-file .env stop api proxy
docker compose --env-file .env exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --force --if-exists "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose --env-file .env exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error' < "$SNAP/geozone_<TS>.dump"
# RustFS 数据卷恢复（会清空 geozone_storagedata 后解压快照）：
docker compose --env-file .env stop storage
docker run --rm -v geozone_storagedata:/data -v "$(cd "$SNAP" && pwd)":/backup:ro rustfs/rustfs:latest \
  sh -c 'rm -rf /data/* /data/.[!.]* 2>/dev/null; tar -xzf /backup/rustfs_<TS>.tar.gz -C /data'
docker compose --env-file .env start storage api proxy
```

## 目录结构

见详细设计 4.1 / 9.5：`app/{core,api,models,schemas,services,repositories,spatial,navigation,utils,tasks}`；`migrations/`（Alembic）；`tests/`。

## 约定

- 对象存储为 RustFS（S3 兼容；MinIO 官方镜像已下架，详见详细设计差异 #11）；应用启动时幂等确保 `S3_BUCKET` 存在。
- 一切表结构变更走 Alembic 迁移（Expand-Contract，见详细设计 3.5），禁止手改生产库。
- 密钥仅从环境变量读取，禁止写入代码/镜像/日志。
- 错误统一走 `app/core/exceptions.py`，响应格式 `{code, message, request_id, details}`。
