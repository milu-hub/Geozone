#!/usr/bin/env bash
# GEOZONE 发布前（迁移前）快照脚本 —— 在 alembic upgrade head 之前执行。
#
# 产物（默认 $BACKUP_DIR/pre_release/<UTC 时间戳>/）：
#   geozone_<TS>.dump        PostgreSQL 自定义格式全库备份（pg_dump -Fc）
#   rustfs_<TS>.tar.gz       RustFS 数据目录归档（容器内 /data）
#   SHA256SUMS               以上两个文件的校验和（sha256sum -c 校验）
#   manifest.txt             元数据：git commit/分支、迁移前 alembic revision、镜像、恢复演练结果
#   $BACKUP_DIR/pre_release/LATEST  最近一次成功快照的时间戳
#
# 行为：
#   1) 记录迁移前 alembic revision、git commit/镜像（备份前现场）；
#   2) 容器内 pg_dump -Fc 全库备份并 docker cp 到宿主机；
#   3) 容器内 tar 归档 RustFS /data 并校验归档可读；
#   4) 生成 SHA256SUMS 并自校验；
#   5) 默认做恢复演练：临时库 pg_restore --exit-on-error，比对 public 表数量与 alembic revision 后删临时库；
#   6) 任一步失败非零退出并写 FAILED 标记，不更新 LATEST；成功后清理容器 /tmp 临时文件。
#
# 用法：
#   geozone-backend/docker/pre_release_snapshot.sh [--skip-restore-drill] [-h|--help]
# 环境变量：
#   BACKUP_DIR             备份根目录，默认 <仓库根>/backups；线上建议独立目录如 /var/backups/geozone
#   ENV_FILE               docker compose 环境变量文件，默认 geozone-backend/.env
#   KEEP_RESTORE_CHECK_DB  设为 1 时保留恢复演练临时库（排障用，默认删除）
set -Eeuo pipefail

# Windows Git Bash(MSYS) 会把容器内 /tmp/... 路径改写成宿主机路径；Linux 上无影响
export MSYS_NO_PATHCONV=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$BACKEND_DIR/.." && pwd)"
ENV_FILE="${ENV_FILE:-$BACKEND_DIR/.env}"
BACKUP_DIR="${BACKUP_DIR:-$REPO_ROOT/backups}"
SNAPSHOT_ROOT="$BACKUP_DIR/pre_release"

usage() {
  cat <<'USAGE'
用法: docker/pre_release_snapshot.sh [选项]

在 alembic upgrade head 之前执行，生成迁移前快照（PostgreSQL 全库 + RustFS 数据目录 + 校验和 + 恢复演练）。

选项:
  --skip-restore-drill   跳过恢复演练（不推荐，仅紧急情况）
  -h, --help             显示本帮助

环境变量:
  BACKUP_DIR             备份根目录，默认 <仓库根>/backups；线上建议独立目录如 /var/backups/geozone
  ENV_FILE               docker compose 环境变量文件，默认 geozone-backend/.env
  KEEP_RESTORE_CHECK_DB  设为 1 时演练后保留临时恢复库（排障用，默认删除）

产物: $BACKUP_DIR/pre_release/<UTC时间戳>/
  geozone_<TS>.dump  rustfs_<TS>.tar.gz  SHA256SUMS  manifest.txt
  $BACKUP_DIR/pre_release/LATEST 记录最近一次成功快照时间戳
USAGE
}

SKIP_RESTORE_DRILL=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-restore-drill) SKIP_RESTORE_DRILL=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

log() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# MSYS_NO_PATHCONV=1 下宿主机路径不会自动转 Windows 形式；交给原生 docker(docker compose) CLI 前需 cygpath 转换。
# Linux 无 cygpath，原样返回。
to_native_path() {
  if command -v cygpath >/dev/null 2>&1; then
    cygpath -w "$1"
  else
    printf '%s' "$1"
  fi
}

# ---- 预检 ----
command -v docker >/dev/null 2>&1 || die "未找到 docker 命令"
docker compose version >/dev/null 2>&1 || die "未找到 docker compose 插件"
[[ -d "$BACKEND_DIR" ]] || die "找不到 geozone-backend 目录"
cd "$BACKEND_DIR"

COMPOSE=(docker compose)
if [[ -f "$ENV_FILE" ]]; then
  COMPOSE+=(--env-file "$(to_native_path "$ENV_FILE")")
fi

RUNNING_SERVICES="$("${COMPOSE[@]}" ps --status running --services 2>/dev/null || true)"
grep -qx 'db' <<<"$RUNNING_SERVICES" || die "db 服务未运行（请先 docker compose up -d）"
grep -qx 'storage' <<<"$RUNNING_SERVICES" || die "storage 服务未运行（请先 docker compose up -d）"
DB_CID="$("${COMPOSE[@]}" ps -q db | head -n 1 | tr -d '\r')"
STORAGE_CID="$("${COMPOSE[@]}" ps -q storage | head -n 1 | tr -d '\r')"
[[ -n "$DB_CID" ]] || die "无法取得 db 容器 ID"
[[ -n "$STORAGE_CID" ]] || die "无法取得 storage 容器 ID"

MAIN_DB="$("${COMPOSE[@]}" exec -T db printenv POSTGRES_DB | tr -d '\r\n')"
[[ -n "$MAIN_DB" ]] || die "无法读取容器内 POSTGRES_DB"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
SNAP_DIR="$SNAPSHOT_ROOT/$TS"
DB_TMP="/tmp/geozone_pre_release_${TS}.dump"
STORAGE_TMP="/tmp/geozone_rustfs_${TS}.tar.gz"
DRILL_DB="geozone_restore_check_$(printf '%s' "$TS" | tr '[:upper:]' '[:lower:]')"
DRILL_DB_CREATED=0

# 在 db 容器内用其自身环境变量执行 psql（避免在宿主机命令行暴露/展开口令变量）
db_psql() {
  local db="$1" sql="$2"
  "${COMPOSE[@]}" exec -T db sh -c 'exec psql -U "$POSTGRES_USER" -d "$1" -v ON_ERROR_STOP=1 -tAc "$2"' sh "$db" "$sql"
}

cleanup() {
  local rc=$?
  if [[ "$DRILL_DB_CREATED" == "1" && "${KEEP_RESTORE_CHECK_DB:-0}" != "1" ]]; then
    "${COMPOSE[@]}" exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists "$1"' sh "$DRILL_DB" >/dev/null 2>&1 || true
  fi
  docker exec "$DB_CID" rm -f "$DB_TMP" >/dev/null 2>&1 || true
  docker exec "$STORAGE_CID" rm -f "$STORAGE_TMP" >/dev/null 2>&1 || true
  if [[ $rc -ne 0 && -d "${SNAP_DIR:-}" ]]; then
    printf 'snapshot failed at %s (exit=%s)\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$rc" > "$SNAP_DIR/FAILED" 2>/dev/null || true
  fi
}
trap cleanup EXIT

mkdir -p "$SNAP_DIR" || die "无法创建快照目录: $SNAP_DIR"
SNAP_DIR_DOCKER="$(to_native_path "$SNAP_DIR")"

# ---- 1) 采集现场元数据（务必在迁移前）----
log "采集发布现场元数据..."
PRE_ALEMBIC="$(db_psql "$MAIN_DB" "SELECT version_num FROM alembic_version" 2>/dev/null | tr -d '\r\n' || true)"
[[ -n "$PRE_ALEMBIC" ]] || PRE_ALEMBIC="(none)"
SRC_TABLES="$(db_psql "$MAIN_DB" "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'" | tr -d '\r\n')"
if [[ "$SRC_TABLES" == "0" ]]; then
  log "警告：当前库 public 表数量为 0（可能尚未初始化）；仍按空库生成快照"
fi
NATIVE_REPO_ROOT="$(to_native_path "$REPO_ROOT")"
GIT_COMMIT="$(git -C "$NATIVE_REPO_ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo unknown)"
GIT_BRANCH="$(git -C "$NATIVE_REPO_ROOT" branch --show-current 2>/dev/null || true)"
[[ -n "$GIT_BRANCH" ]] || GIT_BRANCH="(detached/unknown)"
GIT_DIRTY_COUNT="$((git -C "$NATIVE_REPO_ROOT" status --porcelain 2>/dev/null || true) | wc -l | tr -d ' ')"
IMAGES="$(docker inspect --format '{{.Name}}={{.Config.Image}} ({{.Image}})' $("${COMPOSE[@]}" ps -q) 2>/dev/null | tr '\n' ';' || true)"

# ---- 2) PostgreSQL 全库备份 ----
log "导出 PostgreSQL（库 $MAIN_DB，迁移前 alembic=$PRE_ALEMBIC）..."
"${COMPOSE[@]}" exec -T db sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$1"' sh "$DB_TMP" \
  || die "pg_dump 失败"
"${COMPOSE[@]}" exec -T db sh -c 'pg_restore --list "$1" >/dev/null' sh "$DB_TMP" \
  || die "pg_dump 产物无法解析（pg_restore --list 失败）"
docker cp "$DB_CID:$DB_TMP" "$SNAP_DIR_DOCKER/geozone_${TS}.dump" || die "复制 PG 备份到宿主机失败"
[[ -s "$SNAP_DIR/geozone_${TS}.dump" ]] || die "PG 备份文件为空"

# ---- 3) RustFS 数据目录归档 ----
log "归档 RustFS 数据目录（容器内 /data）..."
"${COMPOSE[@]}" exec -T storage sh -c 'exec tar -czf "$1" -C /data .' sh "$STORAGE_TMP" \
  || die "RustFS 归档失败"
"${COMPOSE[@]}" exec -T storage sh -c 'tar -tzf "$1" >/dev/null' sh "$STORAGE_TMP" \
  || die "RustFS 归档校验失败（tar -t）"
docker cp "$STORAGE_CID:$STORAGE_TMP" "$SNAP_DIR_DOCKER/rustfs_${TS}.tar.gz" || die "复制 RustFS 归档到宿主机失败"
[[ -s "$SNAP_DIR/rustfs_${TS}.tar.gz" ]] || die "RustFS 归档为空"

# ---- 4) 校验和 ----
( cd "$SNAP_DIR" && sha256sum "geozone_${TS}.dump" "rustfs_${TS}.tar.gz" > SHA256SUMS && sha256sum -c SHA256SUMS >/dev/null ) \
  || die "校验和生成/校验失败"

# ---- 5) 恢复演练（默认开启）----
RESTORE_DRILL="skipped"
RESTORED_TABLES="(n/a)"
RESTORED_ALEMBIC="(n/a)"
if [[ "$SKIP_RESTORE_DRILL" != "1" ]]; then
  log "恢复演练：在临时库 $DRILL_DB 执行 pg_restore --exit-on-error ..."
  "${COMPOSE[@]}" exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists "$1"' sh "$DRILL_DB" >/dev/null 2>&1 || true
  "${COMPOSE[@]}" exec -T db sh -c 'createdb -U "$POSTGRES_USER" "$1"' sh "$DRILL_DB" || die "恢复演练：createdb 失败"
  DRILL_DB_CREATED=1
  "${COMPOSE[@]}" exec -T db sh -c 'exec pg_restore -U "$POSTGRES_USER" -d "$1" --exit-on-error "$2"' sh "$DRILL_DB" "$DB_TMP" \
    || die "恢复演练：pg_restore 失败"
  RESTORED_TABLES="$(db_psql "$DRILL_DB" "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'" | tr -d '\r\n')"
  RESTORED_ALEMBIC="$(db_psql "$DRILL_DB" "SELECT version_num FROM alembic_version" 2>/dev/null | tr -d '\r\n' || true)"
  [[ -n "$RESTORED_ALEMBIC" ]] || RESTORED_ALEMBIC="(none)"
  [[ "$RESTORED_TABLES" == "$SRC_TABLES" ]] \
    || die "恢复演练：public 表数量不一致（源=$SRC_TABLES 恢复=$RESTORED_TABLES）"
  if [[ "$PRE_ALEMBIC" != "(none)" && "$RESTORED_ALEMBIC" != "$PRE_ALEMBIC" ]]; then
    die "恢复演练：alembic 版本不一致（源=$PRE_ALEMBIC 恢复=$RESTORED_ALEMBIC）"
  fi
  if [[ "${KEEP_RESTORE_CHECK_DB:-0}" != "1" ]]; then
    "${COMPOSE[@]}" exec -T db sh -c 'dropdb -U "$POSTGRES_USER" --if-exists "$1"' sh "$DRILL_DB" \
      || die "恢复演练：清理临时库失败"
    DRILL_DB_CREATED=0
  fi
  RESTORE_DRILL="passed"
  log "恢复演练通过：public 表 $RESTORED_TABLES 张，alembic=$RESTORED_ALEMBIC"
fi

# ---- 6) manifest 与 LATEST ----
DUMP_BYTES="$(wc -c < "$SNAP_DIR/geozone_${TS}.dump" | tr -d ' ')"
DUMP_SHA="$(sha256sum "$SNAP_DIR/geozone_${TS}.dump" | awk '{print $1}')"
TAR_BYTES="$(wc -c < "$SNAP_DIR/rustfs_${TS}.tar.gz" | tr -d ' ')"
TAR_SHA="$(sha256sum "$SNAP_DIR/rustfs_${TS}.tar.gz" | awk '{print $1}')"
cat > "$SNAP_DIR/manifest.txt" <<EOF
snapshot_kind=pre_release
snapshot_ts=${TS}
created_at_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)
hostname=$(hostname)
project_dir=$(to_native_path "$BACKEND_DIR")
backup_dir=$(to_native_path "$SNAP_DIR")
git_branch=${GIT_BRANCH}
git_commit=${GIT_COMMIT}
git_dirty_files=${GIT_DIRTY_COUNT}
alembic_revision_before=${PRE_ALEMBIC}
source_public_tables=${SRC_TABLES}
restore_drill=${RESTORE_DRILL}
restored_public_tables=${RESTORED_TABLES}
restored_alembic_revision=${RESTORED_ALEMBIC}
postgres_dump=geozone_${TS}.dump
postgres_dump_bytes=${DUMP_BYTES}
postgres_dump_sha256=${DUMP_SHA}
rustfs_archive=rustfs_${TS}.tar.gz
rustfs_archive_bytes=${TAR_BYTES}
rustfs_archive_sha256=${TAR_SHA}
docker_images=${IMAGES}
EOF
printf '%s\n' "$TS" > "$SNAPSHOT_ROOT/LATEST"

log "迁移前快照完成：$SNAP_DIR"
log "  PostgreSQL: geozone_${TS}.dump (${DUMP_BYTES} bytes, sha256=${DUMP_SHA})"
log "  RustFS:     rustfs_${TS}.tar.gz (${TAR_BYTES} bytes, sha256=${TAR_SHA})"
log "  迁移前 alembic=${PRE_ALEMBIC}；恢复演练=${RESTORE_DRILL}"

cat <<EOF

下一步（迁移与启动）：
  cd "$BACKEND_DIR"
  docker compose --env-file "$ENV_FILE" run --rm --no-deps api alembic upgrade head
  docker compose --env-file "$ENV_FILE" up -d --wait

数据回滚参考（先停写；详见 README「发布前快照」）：
  docker compose --env-file "$ENV_FILE" stop api proxy
  docker compose --env-file "$ENV_FILE" exec -T db sh -c 'dropdb -U "\$POSTGRES_USER" --force --if-exists "\$POSTGRES_DB" && createdb -U "\$POSTGRES_USER" "\$POSTGRES_DB"'
  docker compose --env-file "$ENV_FILE" exec -T db sh -c 'pg_restore -U "\$POSTGRES_USER" -d "\$POSTGRES_DB" --exit-on-error' < "$SNAP_DIR/geozone_${TS}.dump"
  # RustFS 恢复：停 storage 后用同镜像解压归档到 /data（详见 README）
EOF
