"""搜索服务（接口文档 11.1）：名称/标签 pg_trgm 检索 + 自定义字段结构化过滤。

范围（scope）：
- mine：我创建的对象；
- workspace：我可访问项目内的对象，以及对我/我所属空间/公开显式授权的对象、区域、图层；
- public：visibility=public 且 status=published 的公共对象。
默认 mine+workspace；可用逗号分隔组合（如 `mine,public`）。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.exceptions import ValidationFailed
from app.models.user import User
from app.repositories.search import (
    ATTR_KEY_PATTERN,
    ATTR_OPS,
    AttrCondition,
    SearchFilter,
    SearchRepository,
    search_scope_condition,
)
from app.schemas.search import SearchContext, SearchItem, SearchResponse
from app.services.object import _parse_bbox
from app.services.permission import PermissionService
from app.spatial.geometry import geom_to_geojson

_SCOPE_VALUES = ("mine", "workspace", "public")
_MAX_ATTR_FILTERS = 20


def _parse_scopes(raw: str | None) -> list[str]:
    if raw is None or not raw.strip():
        return ["mine", "workspace"]
    scopes: list[str] = []
    for token in raw.split(","):
        name = token.strip().lower()
        if not name:
            continue
        if name not in _SCOPE_VALUES:
            raise ValidationFailed(
                "scope 取值应为 mine / workspace / public",
                details={"scope": token},
            )
        if name not in scopes:
            scopes.append(name)
    if not scopes:
        return ["mine", "workspace"]
    return scopes


def _to_number(value: str) -> float | None:
    try:
        number = float(value)
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _parse_attr(raw: str) -> AttrCondition:
    parts = raw.split(":", 2)
    if len(parts) != 3:
        raise ValidationFailed("attrs 过滤格式应为 key:op:value", details={"attrs": raw})
    key, op, value = parts[0].strip(), parts[1].strip().lower(), parts[2].strip()
    if not ATTR_KEY_PATTERN.match(key):
        raise ValidationFailed("attrs 字段键不合法", details={"key": key})
    if op not in ATTR_OPS:
        raise ValidationFailed("不支持的 attrs 过滤算子", details={"op": op})
    if not value:
        raise ValidationFailed("attrs 过滤值不能为空", details={"key": key})
    if op == "in":
        values = [item.strip() for item in value.split(",") if item.strip()]
        if not values:
            raise ValidationFailed("in 算子至少需要一个候选值", details={"key": key})
        if len(values) > 100:
            raise ValidationFailed("in 算子候选值过多", details={"key": key})
        return AttrCondition(key=key, op=op, values=values)
    if op == "between":
        values = [item.strip() for item in value.split(",")]
        if len(values) != 2 or not values[0] or not values[1]:
            raise ValidationFailed(
                "between 算子格式应为 key:between:低值,高值", details={"key": key}
            )
        low, high = values
        low_num, high_num = _to_number(low), _to_number(high)
        if low_num is not None and high_num is not None and low_num > high_num:
            raise ValidationFailed("between 下界不能大于上界", details={"key": key})
        if low_num is None and high_num is None and low > high:
            raise ValidationFailed("between 下界不能大于上界", details={"key": key})
        return AttrCondition(key=key, op=op, values=[low, high])
    return AttrCondition(key=key, op=op, values=[value])


def _parse_attrs(raw_attrs: list[str] | None) -> list[AttrCondition]:
    if not raw_attrs:
        return []
    conditions: list[AttrCondition] = []
    for raw in raw_attrs:
        if not raw.strip():
            continue
        conditions.append(_parse_attr(raw))
        if len(conditions) > _MAX_ATTR_FILTERS:
            raise ValidationFailed(f"attrs 过滤条件不能超过 {_MAX_ATTR_FILTERS} 个")
    return conditions


class SearchService:
    @staticmethod
    def search(
        db: Session,
        user: User,
        *,
        q: str | None,
        scope: str | None,
        type_code: str | None,
        bbox: str | None,
        attrs: list[str] | None,
        page: int,
        page_size: int,
    ) -> SearchResponse:
        scopes = _parse_scopes(scope)
        keyword = q.strip() if q and q.strip() else None
        parsed_bbox = _parse_bbox(bbox) if bbox else None
        parsed_attrs = _parse_attrs(attrs)
        type_filter = type_code.strip() if type_code and type_code.strip() else None

        workspace_roles = PermissionService.user_workspace_roles(db, user.id)
        workspace_ids = list(workspace_roles)
        accessible_project_ids = PermissionService.accessible_project_ids(db, user.id)
        scope_condition = search_scope_condition(
            scopes, user.id, workspace_ids, accessible_project_ids
        )
        flt = SearchFilter(
            q=keyword,
            type_code=type_filter,
            bbox=parsed_bbox,
            attrs=parsed_attrs,
            scope_condition=scope_condition,
        )
        rows, total = SearchRepository.search(db, flt, page=page, page_size=page_size)

        context = SearchRepository.load_context(
            db,
            project_ids={obj.project_id for obj, _, _ in rows},
            region_ids={obj.region_id for obj, _, _ in rows if obj.region_id is not None},
            floor_ids={obj.floor_id for obj, _, _ in rows if obj.floor_id is not None},
        )

        items: list[SearchItem] = []
        for obj, type_value, score in rows:
            floor_name: str | None = None
            building_name: str | None = None
            if obj.floor_id is not None:
                floor_info = context.floors.get(obj.floor_id)
                if floor_info is not None:
                    floor_name, building_name = floor_info
            items.append(
                SearchItem(
                    id=obj.id,
                    name=obj.name,
                    object_type=type_value,
                    context=SearchContext(
                        project=context.projects.get(obj.project_id),
                        region=(
                            context.regions.get(obj.region_id)
                            if obj.region_id is not None
                            else None
                        ),
                        building=building_name,
                        floor=floor_name,
                    ),
                    geometry=geom_to_geojson(obj.geom),
                    score=round(score, 4),
                )
            )
        return SearchResponse(
            items=items, page=page, page_size=page_size, total=total
        )
