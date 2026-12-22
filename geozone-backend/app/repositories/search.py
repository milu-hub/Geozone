"""搜索数据访问：pg_trgm 名称/标签检索 + 自定义字段过滤（接口 11.1）。

权限过滤在 SQL 层完成：由服务层传入范围条件（scope_condition），
仓储只负责与关键词/类型/bbox/自定义字段条件组合查询。
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Numeric, and_, func, literal, or_, select
from sqlalchemy.orm import Session

from app.models.enums import ObjectStatus, ResourceType, Visibility
from app.models.governance import Permission
from app.models.indoor import Floor
from app.models.map import MapObject, MapProject, ObjectType, Region
from app.repositories.permission import grantee_conditions

ATTR_OPS = frozenset({"eq", "in", "like", "gt", "lt", "gte", "lte", "between"})
ATTR_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_number(value: str) -> float | None:
    try:
        number = float(value)
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


@dataclass(frozen=True)
class AttrCondition:
    key: str
    op: str
    values: list[str]


@dataclass(frozen=True)
class SearchFilter:
    q: str | None
    type_code: str | None
    bbox: tuple[float, float, float, float] | None
    attrs: list[AttrCondition]
    scope_condition: Any


def _array_contains(element: Any, value: str) -> Any:
    """JSONB 数组包含某元素（enum_multi 字段检索）。"""
    return element.op("@>")(func.jsonb_build_array(value))


def _attr_condition(cond: AttrCondition) -> Any:
    column = MapObject.custom_attributes
    element = column[cond.key]
    text_expr = func.jsonb_extract_path_text(column, cond.key)
    op = cond.op

    if op == "eq":
        value = cond.values[0]
        parts: list[Any] = [text_expr == value]
        number = _to_number(value)
        if number is not None:
            parts.append(
                and_(
                    func.jsonb_typeof(element) == "number",
                    func.cast(text_expr, Numeric) == number,
                )
            )
        parts.append(
            and_(func.jsonb_typeof(element) == "array", _array_contains(element, value))
        )
        return or_(*parts)

    if op == "in":
        parts = [text_expr.in_(cond.values)]
        for value in cond.values:
            parts.append(
                and_(func.jsonb_typeof(element) == "array", _array_contains(element, value))
            )
        return or_(*parts)

    if op == "like":
        return text_expr.ilike(f"%{_escape_like(cond.values[0])}%", escape="\\")

    if op == "between":
        low, high = cond.values
        low_num, high_num = _to_number(low), _to_number(high)
        if low_num is not None and high_num is not None:
            return and_(
                func.jsonb_typeof(element) == "number",
                func.cast(text_expr, Numeric) >= low_num,
                func.cast(text_expr, Numeric) <= high_num,
            )
        return and_(text_expr >= low, text_expr <= high)

    # gt / lt / gte / lte：数值按数值比较，其余（如 ISO 日期字符串）按文本比较
    value = cond.values[0]
    number = _to_number(value)
    if number is not None:
        numeric_expr = func.cast(text_expr, Numeric)
        comparison = {
            "gt": numeric_expr > number,
            "lt": numeric_expr < number,
            "gte": numeric_expr >= number,
            "lte": numeric_expr <= number,
        }[op]
        return and_(func.jsonb_typeof(element) == "number", comparison)
    text_comparison = {
        "gt": text_expr > value,
        "lt": text_expr < value,
        "gte": text_expr >= value,
        "lte": text_expr <= value,
    }[op]
    return text_comparison


def search_scope_condition(
    scopes: list[str],
    user_id: uuid.UUID,
    workspace_ids: list[uuid.UUID],
    accessible_project_ids: list[uuid.UUID],
) -> Any:
    """搜索范围条件（SQL 层权限过滤）：
    - mine：我创建的对象；
    - workspace：我可访问项目内的对象，或对我/我所属空间/公开显式授权的对象、区域、图层；
    - public：visibility=public 且 status=published。
    """
    parts: list[Any] = []
    for scope in scopes:
        if scope == "mine":
            parts.append(MapObject.owner_id == user_id)
        elif scope == "workspace":
            ws_parts: list[Any] = []
            if accessible_project_ids:
                ws_parts.append(MapObject.project_id.in_(accessible_project_ids))
            conditions = grantee_conditions(user_id, workspace_ids)
            for resource_type, column in (
                (ResourceType.OBJECT.value, MapObject.id),
                (ResourceType.REGION.value, MapObject.region_id),
                (ResourceType.LAYER.value, MapObject.layer_id),
            ):
                ws_parts.append(
                    column.in_(
                        select(Permission.resource_id).where(
                            Permission.resource_type == resource_type,
                            or_(*conditions),
                        )
                    )
                )
            parts.append(or_(*ws_parts))
        elif scope == "public":
            parts.append(
                and_(
                    MapObject.visibility == Visibility.PUBLIC.value,
                    MapObject.status == ObjectStatus.PUBLISHED.value,
                )
            )
    return or_(*parts)


@dataclass
class ContextData:
    projects: dict[uuid.UUID, str]
    regions: dict[uuid.UUID, str]
    floors: dict[uuid.UUID, tuple[str, str | None]]


class SearchRepository:
    @staticmethod
    def _conditions(flt: SearchFilter) -> list[Any]:
        conditions: list[Any] = [
            MapObject.deleted_at.is_(None),
            MapProject.deleted_at.is_(None),
            flt.scope_condition,
        ]
        if flt.type_code:
            conditions.append(ObjectType.code == flt.type_code)
        if flt.bbox is not None:
            min_lng, min_lat, max_lng, max_lat = flt.bbox
            envelope = func.ST_MakeEnvelope(min_lng, min_lat, max_lng, max_lat, 4326)
            conditions.append(func.ST_Intersects(MapObject.geom, envelope))
        if flt.q:
            pattern = f"%{_escape_like(flt.q)}%"
            tags_text = func.coalesce(func.array_to_string(MapObject.tags, " "), "")
            conditions.append(
                or_(
                    func.similarity(MapObject.name, flt.q) > 0.05,
                    MapObject.name.ilike(pattern, escape="\\"),
                    tags_text.ilike(pattern, escape="\\"),
                )
            )
        for cond in flt.attrs:
            conditions.append(_attr_condition(cond))
        return conditions

    @staticmethod
    def search(
        db: Session,
        flt: SearchFilter,
        *,
        page: int,
        page_size: int,
    ) -> tuple[list[tuple[MapObject, str, float]], int]:
        conditions = SearchRepository._conditions(flt)
        total = int(
            db.scalar(
                select(func.count())
                .select_from(MapObject)
                .join(MapProject, MapProject.id == MapObject.project_id)
                .join(ObjectType, ObjectType.id == MapObject.object_type_id)
                .where(*conditions)
            )
            or 0
        )
        score: Any
        order_by: tuple[Any, ...]
        if flt.q:
            score = func.greatest(
                func.similarity(MapObject.name, flt.q),
                func.similarity(
                    func.coalesce(func.array_to_string(MapObject.tags, " "), ""), flt.q
                ),
            )
            order_by = (score.desc(), MapObject.updated_at.desc(), MapObject.id.desc())
        else:
            score = literal(1.0)
            order_by = (MapObject.updated_at.desc(), MapObject.id.desc())
        rows = db.execute(
            select(MapObject, ObjectType.code, score.label("score"))
            .join(MapProject, MapProject.id == MapObject.project_id)
            .join(ObjectType, ObjectType.id == MapObject.object_type_id)
            .where(*conditions)
            .order_by(*order_by)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        items = [(row[0], str(row[1]), float(row[2])) for row in rows]
        return items, total

    @staticmethod
    def load_context(
        db: Session,
        *,
        project_ids: set[uuid.UUID],
        region_ids: set[uuid.UUID],
        floor_ids: set[uuid.UUID],
    ) -> ContextData:
        projects: dict[uuid.UUID, str] = {}
        regions: dict[uuid.UUID, str] = {}
        floors: dict[uuid.UUID, tuple[str, str | None]] = {}

        if project_ids:
            project_rows = db.execute(
                select(MapProject.id, MapProject.name).where(MapProject.id.in_(project_ids))
            ).all()
            projects = {row[0]: str(row[1]) for row in project_rows}

        if region_ids:
            region_rows = db.execute(
                select(Region.id, Region.name).where(
                    Region.id.in_(region_ids), Region.deleted_at.is_(None)
                )
            ).all()
            regions = {row[0]: str(row[1]) for row in region_rows}

        if floor_ids:
            floor_rows = db.execute(
                select(Floor.id, Floor.name, Floor.building_id).where(
                    Floor.id.in_(floor_ids), Floor.deleted_at.is_(None)
                )
            ).all()
            building_ids = {row[2] for row in floor_rows}
            building_names: dict[uuid.UUID, str] = {}
            if building_ids:
                building_rows = db.execute(
                    select(MapObject.id, MapObject.name).where(
                        MapObject.id.in_(building_ids), MapObject.deleted_at.is_(None)
                    )
                ).all()
                building_names = {row[0]: str(row[1]) for row in building_rows}
            floors = {
                row[0]: (str(row[1]), building_names.get(row[2])) for row in floor_rows
            }

        return ContextData(projects=projects, regions=regions, floors=floors)
