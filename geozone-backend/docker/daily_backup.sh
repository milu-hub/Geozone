#!/usr/bin/env bash
# GEOZONE 每日备份脚本（详细设计 8.3）——由宿主机 cron 每日 02:00 执行。
#
# 备份对象：
#   1) PostgreSQL：pg_dump -Fc 全库备份（容器内执行后 docker cp 到宿主机）；
#   2) RustFS：经 api 容器内 S3 客户端把桶内对象流式打包为 tar.gz（docker/backup_rustfs.py）；
#   3) SHA256SUMS / manifest.txt；并更新 $BACKUP_DIR/daily/LATEST。
#
# 保留策略（默认）：daily 保留 7 天；每周日（UTC 主机本地周日）额外复制一份到 weekly，保留 4 周。
# 仅清理 $BACKUP_DIR/daily 与 $BACKUP_DIR/weekly 下符合 YYYYMMDDTHHMMSSZ 命名且早于保留期的目录。
#
# 用法：
#   geozone-backend/docker/daily_backup.sh [-h|--help]
# 环境变量：
#   BACKUP_DIR        备份根目录，默认 <仓库根>/backups；线上建议 /var/backups/geozone
#   ENV_FILE          docker compose 环境变量文件，默认 geozone-backend/.env
#   KEEP_DAILY_DAYS   每日备份保留天数，默认 7
#   KEEP_WEEKLY_DAYS  每周备份保留天数，默认 28
#   FORCE_WEEKLY      设为 1 时无论星期几都额外生成 weekly 副本（测试/手动补档用）
#
# Cron 示例（每日 02:00）：
#   0 2 * * * cd /opt/geozone && BACKUP_DIR=/var/backups/geozone geozone-backend/docker/daily_backup.sh >> /var/log/geozone-backup.log 2>&1
set -Eeuo pipefail

# Windows Git Bash(MSYS) 会把容器内 /tmp/... 路径改写成宿主机路径；Linux 上无影响
export MSYS_NO_PATHCONV=1

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$BACKEND_DIR/.." && pwd)"
ENV_FILE="${ENV_FILE:-$BACKEND_DIR/.env}"
BACKUP_DIR="${BACKUP_DIR:-$REPO_ROOT/backups}"
DAILY_ROOT="$BACKUP_DIR/daily"
WEEKLY_ROOT="$BACKUP_DIR/weekly"
KEEP_DAILY_DAYS="${KEEP_DAILY_DAYS:-7}"
KEEP_WEEKLY_DAYS="${KEEP_WEEKLY_DAYS:-28}"
FORCE_WEEKLY="${FORCE_WEEKLY:-0}"

usage() {
  cat <<'USAGE'
用法: docker/daily_backup.sh [选项]

每日备份 PostgreSQL（pg_dump -Fc）与 RustFS 桶对象（tar.gz），生成 SHA256SUMS 与 manifest.txt，
并按保留策略清理旧备份（daily 默认 7 天，weekly 默认 28 天；周日额外生成 weekly 副本）。

选项:
  -h, --help  显示本帮助

环境变量:
  BACKUP_DIR        备份根目录（默认 <仓库根>/backups；线上建议 /var/backups/geozone）
  ENV_FILE          docker compose 环境文件（默认 geozone-backend/.env）
  KEEP_DAILY_DAYS   每日备份保留天数（默认 7）
  KEEP_WEEKLY_DAYS  每周备份保留天数（默认 28）
  FORCE_WEEKLY      设为 1 时强制生成 weekly 副本（测试/手动补档）

产物: $BACKUP_DIR/daily/<UTC时间戳>/{geozone_<TS>.dump,rustfs_<TS>.tar.gz,SHA256SUMS,manifest.txt}
      $BACKUP_DIR/weekly/<UTC时间戳>/（每周日）
      $BACKUP_DIR/daily/LATEST 记录最近一次成功备份时间戳

Cron 示例（每日 02:00）:
  0 2 * * * cd /opt/geozone && BACKUP_DIR=/var/backups/geozone geozone-backend/docker/daily_backup.sh >> /var/log/geozone-backup.log 2>&1
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1" >&2; usage >&2; exit 2 ;;
  esac
done

log() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

# MSYS_NO_PATHCONV=1 下把宿主机路径转成原生 CLI 可识别的形式（Linux 原样返回）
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
[[ "$KEEP_DAILY_DAYS" =~ ^[0-9]+$ ]] || die "KEEP_DAILY_DAYS 必须为非负整数"
[[ "$KEEP_WEEKLY_DAYS" =~ ^[0-9]+$ ]] || die "KEEP_WEEKLY_DAYS 必须为非负整数"
cd "$BACKEND_DIR"

COMPOSE=(docker compose)
if [[ -f "$ENV_FILE" ]]; then
  COMPOSE+=(--env-file "$(to_native_path "$ENV_FILE")")
fi

RUNNING_SERVICES="$("${COMPOSE[@]}" ps --status running --services 2>/dev/null || true)"
grep -qx 'db' <<<"$RUNNING_SERVICES" || die "db 服务未运行（请先 docker compose up -d）"
grep -qx 'storage' <<<"$RUNNING_SERVICES" || die "storage 服务未运行（请先 docker compose up -d）"
grep -qx 'api' <<<"$RUNNING_SERVICES" || die "api 服务未运行（RustFS 对象备份依赖 api 容器内 S3 客户端）"
DB_CID="$("${COMPOSE[@]}" ps -q db | head -n 1 | tr -d '\r')"
[[ -n "$DB_CID" ]] || die "无法取得 db 容器 ID"

TS="$(date -u +%Y%m%dT%H%M%SZ)"
SNAP_DIR="$DAILY_ROOT/$TS"
WORK_DIR="$DAILY_ROOT/.tmp_${TS}_$$"
DB_TMP="/tmp/geozone_daily_${TS}.dump"

mkdir -p "$DAILY_ROOT"
mkdir -p "$WORK_DIR"
WORK_DOCKER="$(to_native_path "$WORK_DIR")"

cleanup() {
  local rc=$?
  docker exec "$DB_CID" rm -f "$DB_TMP" >/dev/null 2>&1 || true
  if [[ -n "${WORK_DIR:-}" && -d "$WORK_DIR" ]]; then
    rm -rf -- "$WORK_DIR" >/dev/null 2>&1 || true
  fi
  if [[ $rc -ne 0 ]]; then
    log "每日备份失败（exit=$rc），未更新 LATEST"
  fi
}
trap cleanup EXIT

# ---- 0) 现场元数据 ----
log "开始每日备份 TS=$TS BACKUP_DIR=$BACKUP_DIR"
ALEMBIC_REV="$("${COMPOSE[@]}" exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT version_num FROM alembic_version"' 2>/dev/null | tr -d '\r\n' || true)"
[[ -n "$ALEMBIC_REV" ]] || ALEMBIC_REV="(none)"
NATIVE_REPO_ROOT="$(to_native_path "$REPO_ROOT")"
GIT_COMMIT="$(git -C "$NATIVE_REPO_ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo unknown)"

# ---- 1) PostgreSQL 备份 ----
log "导出 PostgreSQL（pg_dump -Fc）..."
"${COMPOSE[@]}" exec -T db sh -c 'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f "$1"' sh "$DB_TMP" \
  || die "pg_dump 失败"
"${COMPOSE[@]}" exec -T db sh -c 'pg_restore --list "$1" >/dev/null' sh "$DB_TMP" \
  || die "pg_dump 产物无法解析（pg_restore --list 失败）"
docker cp "$DB_CID:$DB_TMP" "$WORK_DOCKER/geozone_${TS}.dump" || die "复制 PG 备份到宿主机失败"
[[ -s "$WORK_DIR/geozone_${TS}.dump" ]] || die "PG 备份文件为空"

# ---- 2) RustFS 桶对象备份（流式 tar.gz）----
log "备份 RustFS 桶对象（经 api 容器 S3 客户端流式打包）..."
"${COMPOSE[@]}" exec -T api python - < "$SCRIPT_DIR/backup_rustfs.py" > "$WORK_DIR/rustfs_${TS}.tar.gz" \
  || die "RustFS 备份失败"
[[ -s "$WORK_DIR/rustfs_${TS}.tar.gz" ]] || die "RustFS 归档为空"
( cd "$WORK_DIR" && tar -tzf "rustfs_${TS}.tar.gz" >/dev/null ) \
  || die "RustFS 归档校验失败（tar -tzf）"

# ---- 3) 校验和与 manifest ----
log "生成校验和与 manifest..."
( cd "$WORK_DIR" && sha256sum "geozone_${TS}.dump" "rustfs_${TS}.tar.gz" > SHA256SUMS && sha256sum -c SHA256SUMS >/dev/null ) \
  || die "校验和生成/校验失败"

WEEKLY_SUNDAY="no"
if [[ "$(date +%u)" == "7" || "$FORCE_WEEKLY" == "1" ]]; then
  WEEKLY_SUNDAY="yes"
fi
DUMP_BYTES="$(wc -c < "$WORK_DIR/geozone_${TS}.dump" | tr -d ' ')"
DUMP_SHA="$(sha256sum "$WORK_DIR/geozone_${TS}.dump" | awk '{print $1}')"
TAR_BYTES="$(wc -c < "$WORK_DIR/rustfs_${TS}.tar.gz" | tr -d ' ')"
TAR_SHA="$(sha256sum "$WORK_DIR/rustfs_${TS}.tar.gz" | awk '{print $1}')"
cat > "$WORK_DIR/manifest.txt" <<EOF
backup_kind=daily
snapshot_ts=${TS}
created_at_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)
hostname=$(hostname)
backup_dir=$(to_native_path "$BACKUP_DIR")
git_commit=${GIT_COMMIT}
alembic_revision=${ALEMBIC_REV}
keep_daily_days=${KEEP_DAILY_DAYS}
keep_weekly_days=${KEEP_WEEKLY_DAYS}
weekly_copy=${WEEKLY_SUNDAY}
postgres_dump=geozone_${TS}.dump
postgres_dump_bytes=${DUMP_BYTES}
postgres_dump_sha256=${DUMP_SHA}
rustfs_archive=rustfs_${TS}.tar.gz
rustfs_archive_bytes=${TAR_BYTES}
rustfs_archive_sha256=${TAR_SHA}
EOF

mv "$WORK_DIR" "$SNAP_DIR" || die "归档目录落地失败"
SNAP_DIR_DONE="$SNAP_DIR"

# ---- 4) 每周日副本（保留 4 周）----
if [[ "$WEEKLY_SUNDAY" == "yes" ]]; then
  mkdir -p "$WEEKLY_ROOT"
  if [[ -e "$WEEKLY_ROOT/$TS" ]]; then
    rm -rf -- "$WEEKLY_ROOT/$TS"
  fi
  if ! cp -al "$SNAP_DIR_DONE" "$WEEKLY_ROOT/$TS" 2>/dev/null; then
    cp -a "$SNAP_DIR_DONE" "$WEEKLY_ROOT/$TS" || die "生成 weekly 副本失败"
  fi
  log "已生成 weekly 副本: $WEEKLY_ROOT/$TS"
fi

# ---- 5) 保留策略清理 ----
prune_old() {
  local root="$1" keep_days="$2" cutoff name d removed=0
  [[ -d "$root" ]] || { echo 0; return 0; }
  cutoff="$(date -u -d "-${keep_days} days" +%Y%m%dT%H%M%SZ)"
  for d in "$root"/*; do
    [[ -e "$d" ]] || continue
    name="$(basename "$d")"
    [[ "$name" =~ ^[0-9]{8}T[0-9]{6}Z$ ]] || continue
    if [[ "$name" < "$cutoff" ]]; then
      rm -rf -- "$d"
      removed=$((removed + 1))
    fi
  done
  echo "$removed"
}

PRUNED_DAILY="$(prune_old "$DAILY_ROOT" "$KEEP_DAILY_DAYS")"
PRUNED_WEEKLY="$(prune_old "$WEEKLY_ROOT" "$KEEP_WEEKLY_DAYS")"
printf '%s\n' "$TS" > "$DAILY_ROOT/LATEST"

log "每日备份完成：$SNAP_DIR"
log "  PostgreSQL: geozone_${TS}.dump (${DUMP_BYTES} bytes, sha256=${DUMP_SHA})"
log "  RustFS:     rustfs_${TS}.tar.gz (${TAR_BYTES} bytes, sha256=${TAR_SHA})"
log "  清理旧备份：daily=${PRUNED_DAILY} weekly=${PRUNED_WEEKLY}；weekly_copy=${WEEKLY_SUNDAY}"
