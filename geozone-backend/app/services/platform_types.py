"""平台预置对象类型：室内相关系统类型（building/space/door 等）按需幂等创建。

详细设计未给出平台预置清单（概要 4.4 允许平台模板），室内接口 9.1/10.1/10.3/10.5
需要一个可挂靠的 object_type；此处按 code 懒创建平台级类型（project_id IS NULL,
is_system=true），重复调用无副作用。
"""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.map import ObjectType

PLATFORM_INDOOR_TYPES: dict[str, tuple[str, str]] = {
    "building": ("建筑", "polygon"),
    "building_entrance": ("建筑入口", "point"),
    "space": ("室内空间", "polygon"),
    "door": ("门", "point"),
    "connector": ("楼层连接器", "point"),
}


def find_platform_type(db: Session, code: str) -> ObjectType | None:
    return db.scalar(
        select(ObjectType).where(
            ObjectType.project_id.is_(None),
            ObjectType.code == code,
            ObjectType.deleted_at.is_(None),
        )
    )


def ensure_platform_type(db: Session, code: str) -> ObjectType:
    """取得平台预置类型；不存在时创建（事务级 advisory lock 防止并发重复插入）。"""
    spec = PLATFORM_INDOOR_TYPES.get(code)
    if spec is None:
        raise ValueError(f"未定义的平台预置类型: {code}")
    existing = find_platform_type(db, code)
    if existing is not None:
        return existing

    # (project_id, code) 唯一约束对 NULL project_id 不生效，用事务级锁串行化创建
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('geozone_platform_object_types'))"))
    existing = find_platform_type(db, code)
    if existing is not None:
        return existing

    name, geometry_kind = spec
    object_type = ObjectType(
        project_id=None,
        code=code,
        name=name,
        geometry_kind=geometry_kind,
        is_system=True,
    )
    db.add(object_type)
    db.flush()
    return object_type
