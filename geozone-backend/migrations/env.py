from __future__ import annotations

from logging.config import fileConfig
from typing import Any

from alembic import context
from sqlalchemy import create_engine, pool, text

import app.models  # noqa: F401  # 确保所有 ORM 模型已注册到 Base.metadata
from app.core.config import get_settings
from app.core.database import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# 离线模式下的兜底排除名单；在线模式会动态查询扩展自带的全部表/视图（PostGIS/tiger 等）
_KNOWN_SYSTEM_TABLES = {"spatial_ref_sys", "geometry_columns", "geography_columns"}


def _extension_relations() -> set[str]:
    """查询属于任意 PostgreSQL 扩展的表/视图（pg_depend deptype='e'），autogenerate 时忽略。

    使用独立连接探测：避免在迁移主连接上触发 SQLAlchemy 隐式事务，
    否则 alembic 会认为事务已由外部管理而不提交（DDL 会被静默回滚）。
    """
    probe = create_engine(get_url(), poolclass=pool.NullPool)
    try:
        with probe.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT DISTINCT c.relname FROM pg_class c "
                    "JOIN pg_depend d ON d.objid = c.oid "
                    "JOIN pg_extension e ON d.refobjid = e.oid "
                    "WHERE d.deptype = 'e' AND c.relkind IN ('r', 'p', 'v', 'm')"
                )
            )
            return {row[0] for row in rows}
    finally:
        probe.dispose()


def _make_include_object(excluded: set[str]) -> Any:
    def include_object(obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any) -> bool:
        if type_ == "table" and name in excluded:
            return False
        if type_ == "index" and reflected:
            table = getattr(obj, "table", None)
            if table is not None and getattr(table, "name", None) in excluded:
                return False
        return True

    return include_object


def get_url() -> str:
    # 始终以环境变量配置为准（详细设计 10.4），不把连接串写进 alembic.ini
    return get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=_make_include_object(_KNOWN_SYSTEM_TABLES),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    excluded = _KNOWN_SYSTEM_TABLES | _extension_relations()
    connectable = create_engine(get_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=_make_include_object(excluded),
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
