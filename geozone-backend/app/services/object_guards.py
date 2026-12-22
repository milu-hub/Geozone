"""对象删除守卫：建筑/空间等室内实体的引用完整性检查（接口 8.5）。

在通用对象删除（软删）前调用，存在依赖数据时抛 422 VALIDATION_ERROR 并给出 details 计数：
- 任意对象：存在未删除子对象（parent_id 指向本对象，如 building_entrance）→ children
- 建筑（buildings 行存在）：未删除楼层 → floors；未删除跨层连接器 → connectors
- 空间（spaces 行存在）：未删除门引用（space_a/space_b）→ doors；同层连接引用 → connections

门（doors）、跨层连接器（connectors）与同层连接（connections）本身没有入向引用，
删除不被拦截（连接的删除走 10.4；门/连接器走 8.5）；其完整性守卫位于引用方
（如删空间拦截门、删楼层拦截门/连接/连接器、改门引用空间须同层）。
"""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ValidationFailed
from app.models.indoor import Building, Connection, Connector, Door, Floor, Space
from app.models.map import MapObject


def check_object_deletable(db: Session, obj: MapObject) -> None:
    """对象存在引用依赖时抛 ValidationFailed（details 为各类依赖计数）。"""
    details: dict[str, int] = {}

    children = int(
        db.scalar(
            select(func.count())
            .select_from(MapObject)
            .where(MapObject.parent_id == obj.id, MapObject.deleted_at.is_(None))
        )
        or 0
    )
    if children:
        details["children"] = children

    if db.get(Building, obj.id) is not None:
        floors = int(
            db.scalar(
                select(func.count())
                .select_from(Floor)
                .where(Floor.building_id == obj.id, Floor.deleted_at.is_(None))
            )
            or 0
        )
        if floors:
            details["floors"] = floors
        connectors = int(
            db.scalar(
                select(func.count())
                .select_from(Connector)
                .join(MapObject, MapObject.id == Connector.object_id)
                .where(
                    Connector.building_id == obj.id,
                    MapObject.deleted_at.is_(None),
                )
            )
            or 0
        )
        if connectors:
            details["connectors"] = connectors

    if db.get(Space, obj.id) is not None:
        doors = int(
            db.scalar(
                select(func.count())
                .select_from(Door)
                .join(MapObject, MapObject.id == Door.object_id)
                .where(
                    or_(Door.space_a_id == obj.id, Door.space_b_id == obj.id),
                    MapObject.deleted_at.is_(None),
                )
            )
            or 0
        )
        if doors:
            details["doors"] = doors
        connections = int(
            db.scalar(
                select(func.count())
                .select_from(Connection)
                .where(
                    or_(
                        Connection.space_a_id == obj.id,
                        Connection.space_b_id == obj.id,
                    )
                )
            )
            or 0
        )
        if connections:
            details["connections"] = connections

    if details:
        raise ValidationFailed("对象仍被其他数据引用，无法删除", details=details)
