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

## 目录结构

见详细设计 4.1 / 9.5：`app/{core,api,models,schemas,services,repositories,spatial,navigation,utils,tasks}`；`migrations/`（Alembic）；`tests/`。

## 约定

- 对象存储为 RustFS（S3 兼容；MinIO 官方镜像已下架，详见详细设计差异 #11）；应用启动时幂等确保 `S3_BUCKET` 存在。
- 一切表结构变更走 Alembic 迁移（Expand-Contract，见详细设计 3.5），禁止手改生产库。
- 密钥仅从环境变量读取，禁止写入代码/镜像/日志。
- 错误统一走 `app/core/exceptions.py`，响应格式 `{code, message, request_id, details}`。
