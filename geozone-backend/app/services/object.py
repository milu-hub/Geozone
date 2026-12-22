"""地图对象服务：CRUD、属性校验、双列几何、版本快照、历史恢复、分块下发（接口 8.1~8.7）。"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    AttributeValidationFailed,
    Forbidden,
    GeometryInvalid,
    NotFound,
    ObjectVersionConflict,
    ValidationFailed,
)
from app.core.redis import (
    OBJECT_CACHE_TTL,
    PROJECT_CHUNK_CACHE_TTL,
    bbox_hash,
    cache_get,
    cache_set,
    group_object_cache_key,
    object_cache_key,
    project_bbox_cache_key,
)
from app.models.enums import EditAction, PermissionLevel, Visibility
from app.models.governance import EditLog, ObjectVersion
from app.models.indoor import Floor
from app.models.map import AttributeDefinition, MapLayer, MapObject, ObjectType, Region
from app.models.user import User
from app.repositories.layer import LayerRepository
from app.repositories.object import ChunkFilter, ObjectRepository
from app.repositories.object_type import AttributeDefinitionRepository, ObjectTypeRepository
from app.repositories.project import ProjectRepository
from app.repositories.region import RegionRepository
from app.repositories.versioning import EditLogRepository, ObjectVersionRepository
from app.schemas.object import (
    ObjectChunkOut,
    ObjectCreateRequest,
    ObjectHistoryItem,
    ObjectOut,
    ObjectUpdateRequest,
)
from app.services import professional as prof
from app.services.cache_invalidation import invalidate_object_write_caches
from app.services.object_guards import check_object_deletable
from app.services.object_lock import ObjectLockService
from app.services.object_snapshot import apply_snapshot, build_snapshot
from app.services.permission import PermissionService
from app.spatial.anchor import local_to_wgs84
from app.spatial.geometry import geojson_to_wkt, geom_to_geojson

_GEOMETRY_TYPES: dict[str, set[str]] = {
    "point": {"Point"},
    "line": {"LineString", "MultiLineString"},
    "polygon": {"Polygon", "MultiPolygon"},
    "any": {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"},
}

_EDIT_FIELDS = {
    "name",
    "description",
    "geometry",
    "local_geometry",
    "floor_id",
    "layer_id",
    "region_id",
    "parent_id",
    "tags",
    "style",
    "custom_attributes",
    "visibility",
    "status",
    "professional",
}


# ---- 解析与校验辅助 ----


def _parse_bbox(value: str) -> tuple[float, float, float, float]:
    parts = value.split(",")
    if len(parts) != 4:
        raise ValidationFailed("bbox 格式应为 minLng,minLat,maxLng,maxLat")
    try:
        min_lng, min_lat, max_lng, max_lat = (float(part) for part in parts)
    except ValueError as exc:
        raise ValidationFailed("bbox 坐标必须为数值") from exc
    if not all(math.isfinite(v) for v in (min_lng, min_lat, max_lng, max_lat)):
        raise ValidationFailed("bbox 坐标必须为有限数值")
    if not (
        -180 <= min_lng <= 180
        and -180 <= max_lng <= 180
        and -90 <= min_lat <= 90
        and -90 <= max_lat <= 90
    ):
        raise ValidationFailed("bbox 坐标超出 WGS84 范围")
    if min_lng >= max_lng or min_lat >= max_lat:
        raise ValidationFailed("bbox 需满足 minLng < maxLng 且 minLat < maxLat")
    return min_lng, min_lat, max_lng, max_lat


def _parse_dt(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationFailed("updated_since 需为 ISO8601 时间") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _allowed_types(geometry_kind: str) -> set[str]:
    return set(_GEOMETRY_TYPES.get(geometry_kind, _GEOMETRY_TYPES["any"]))


def _is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    if isinstance(value, list) and not value:
        return True
    return False


def _validate_attr_value(defn: AttributeDefinition, value: Any) -> str | None:
    field_type = defn.field_type
    options = defn.options
    if field_type in ("text", "longtext", "phone", "file", "image"):
        return None if isinstance(value, str) else "需为字符串"
    if field_type == "number":
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
        ):
            return "需为数值"
        return None
    if field_type == "bool":
        return None if isinstance(value, bool) else "需为布尔值"
    if field_type == "datetime":
        if not isinstance(value, str):
            return "需为 ISO8601 时间字符串"
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return "需为 ISO8601 时间字符串"
        return None
    if field_type == "enum_single":
        if isinstance(options, list) and value not in options:
            return "取值不在候选列表中"
        if not isinstance(value, (str, int, float, bool)):
            return "需为单个枚举值"
        return None
    if field_type == "enum_multi":
        if not isinstance(value, list):
            return "需为数组"
        if isinstance(options, list):
            for item in value:
                if item not in options:
                    return "存在不在候选列表中的取值"
        else:
            for item in value:
                if not isinstance(item, (str, int, float, bool)):
                    return "枚举项格式错误"
        return None
    if field_type == "relation":
        if isinstance(value, str):
            return None
        if isinstance(value, list) and all(isinstance(v, str) for v in value):
            return None
        return "需为字符串或字符串数组"
    return None


def _validate_custom_attributes(
    db: Session,
    object_type_id: uuid.UUID,
    provided: dict[str, Any] | None,
    bypass: bool,
) -> dict[str, Any]:
    result: dict[str, Any] = dict(provided or {})
    if bypass:
        return result
    defs = AttributeDefinitionRepository.list_for_type(db, object_type_id)
    known = {d.key for d in defs}
    for key in result:
        if key not in known:
            raise AttributeValidationFailed(
                f"未定义的字段: {key}",
                details={"field": key, "reason": "未定义的字段"},
            )
    for defn in defs:
        if defn.key not in result:
            if defn.default_value is not None:
                result[defn.key] = defn.default_value
            elif defn.required:
                raise AttributeValidationFailed(
                    f"缺少必填字段: {defn.key}",
                    details={"field": defn.key, "reason": "必填字段缺失"},
                )
        if defn.key in result:
            value = result[defn.key]
            if _is_missing(value):
                if defn.required:
                    raise AttributeValidationFailed(
                        f"缺少必填字段: {defn.key}",
                        details={"field": defn.key, "reason": "必填字段缺失"},
                    )
                continue
            reason = _validate_attr_value(defn, value)
            if reason is not None:
                raise AttributeValidationFailed(
                    f"字段 {defn.key} 校验失败: {reason}",
                    details={"field": defn.key, "reason": reason},
                )
    return result


def _validate_layer(db: Session, project_id: uuid.UUID, layer_id: uuid.UUID) -> None:
    layer: MapLayer | None = LayerRepository.get(db, layer_id)
    if layer is None or layer.project_id != project_id:
        raise NotFound("图层不存在")


def _validate_region(db: Session, project_id: uuid.UUID, region_id: uuid.UUID) -> None:
    region: Region | None = RegionRepository.get(db, region_id)
    if region is None or region.project_id != project_id:
        raise NotFound("区域不存在")


def _validate_parent(
    db: Session,
    project_id: uuid.UUID,
    parent_id: uuid.UUID | None,
    *,
    self_id: uuid.UUID | None = None,
) -> None:
    if parent_id is None:
        return
    if self_id is not None and parent_id == self_id:
        raise ValidationFailed("对象不能以自身为父对象")
    parent = ObjectRepository.get(db, parent_id)
    if parent is None or parent.project_id != project_id:
        raise NotFound("父对象不存在")
    if self_id is not None:
        visited: set[uuid.UUID] = {parent.id}
        current = parent
        while current.parent_id is not None:
            if current.parent_id == self_id:
                raise ValidationFailed("父对象关系不能成环")
            if current.parent_id in visited:
                break
            visited.add(current.parent_id)
            nxt = db.get(MapObject, current.parent_id)
            if nxt is None:
                break
            current = nxt


def _load_floor(db: Session, project_id: uuid.UUID, floor_id: uuid.UUID) -> Floor:
    floor = ObjectRepository.get_floor_in_project(db, floor_id, project_id)
    if floor is None:
        raise NotFound("楼层不存在")
    return floor


def _derive_indoor_geom(floor: Floor, local_wkt: object) -> WKTElement:
    local_shape = to_shape(cast("WKBElement | WKTElement", local_wkt))
    try:
        transformed = local_to_wgs84(floor.anchor, local_shape)
    except ValueError as exc:
        raise GeometryInvalid("楼层锚定配置无效，无法派生 WGS84 几何") from exc
    return WKTElement(transformed.wkt, srid=4326)


def _build_out(obj: MapObject, professional: dict[str, Any] | None) -> ObjectOut:
    indoor = obj.floor_id is not None
    return ObjectOut(
        id=obj.id,
        project_id=obj.project_id,
        object_type_id=obj.object_type_id,
        layer_id=obj.layer_id,
        region_id=obj.region_id,
        parent_id=obj.parent_id,
        name=obj.name,
        description=obj.description or "",
        geometry=None if indoor else geom_to_geojson(obj.geom),
        local_geometry=geom_to_geojson(obj.local_geom) if indoor else None,
        floor_id=obj.floor_id,
        tags=list(obj.tags or []),
        style=dict(obj.style or {}),
        custom_attributes=dict(obj.custom_attributes or {}),
        visibility=obj.visibility,
        status=obj.status,
        version=obj.version,
        owner_id=obj.owner_id,
        created_at=obj.created_at,
        updated_at=obj.updated_at,
        professional=professional,
    )


def _to_outs(db: Session, objects: list[MapObject]) -> list[ObjectOut]:
    prof_map = prof.serialize_many(db, objects)
    return [_build_out(obj, prof_map.get(obj.id)) for obj in objects]


def _object_out(db: Session, obj: MapObject) -> ObjectOut:
    return _to_outs(db, [obj])[0]


def _professional_code(object_type: ObjectType | None) -> str | None:
    if object_type is None:
        return None
    return object_type.code if object_type.code in prof.PROFESSIONAL_MODELS else None


class ObjectService:
    # ---- 8.1 分块下发 ----

    @staticmethod
    def list_objects(
        db: Session,
        user: User,
        project_id: uuid.UUID,
        *,
        bbox: str | None,
        floor_id: uuid.UUID | None,
        type_value: str | None,
        layer_id: uuid.UUID | None,
        region_id: uuid.UUID | None,
        q: str | None,
        updated_since: str | None,
        page: int,
        page_size: int,
        if_none_match: str | None = None,
    ) -> tuple[ObjectChunkOut | None, str, int, bool]:
        project = ProjectRepository.get(db, project_id)
        if project is None:
            raise NotFound("项目不存在")

        workspace_roles = PermissionService.user_workspace_roles(db, user.id)
        project_roles = PermissionService.project_roles(
            db, [project], user.id, workspace_roles=workspace_roles
        )
        project_role = project_roles.get(project.id)
        extra = (
            None
            if project_role is not None
            else PermissionService.accessible_object_condition(user.id, list(workspace_roles))
        )
        parsed_bbox = _parse_bbox(bbox) if bbox else None
        parsed_since = _parse_dt(updated_since) if updated_since else None
        query_parts = (
            parsed_bbox,
            floor_id,
            type_value,
            layer_id,
            region_id,
            q,
            parsed_since,
            page,
            page_size,
        )
        cache_key: str | None = None
        if project_role is not None:
            cache_seed = f"project:{project_id}|" + "|".join(
                str(part) for part in query_parts
            )
            cache_key = project_bbox_cache_key(
                str(project.workspace_id), bbox_hash(cache_seed)
            )
            cached_raw = cache_get(cache_key)
            if cached_raw is not None:
                try:
                    cached_payload = json.loads(cached_raw)
                    cached_chunk = ObjectChunkOut.model_validate(cached_payload["chunk"])
                    cached_etag = str(cached_payload["etag"])
                    cached_total = int(cached_payload["total"])
                    if if_none_match:
                        candidates = [part.strip() for part in if_none_match.split(",")]
                        if "*" in candidates or cached_etag in candidates:
                            return None, cached_etag, cached_total, True
                    return cached_chunk, cached_etag, cached_total, False
                except Exception:  # noqa: BLE001 - 缓存损坏按 miss 回源
                    pass

        flt = ChunkFilter(
            bbox=parsed_bbox,
            floor_id=floor_id,
            type_value=type_value,
            layer_id=layer_id,
            region_id=region_id,
            q=q,
            updated_since=parsed_since,
            extra_condition=extra,
        )
        total, max_version, max_updated = ObjectRepository.chunk_stats(db, project_id, flt)
        if total == 0 and project_role is None:
            raise Forbidden("无权访问该项目")

        seed = "|".join(
            str(part)
            for part in (
                *query_parts,
                total,
                max_version,
                max_updated,
            )
        )
        etag = '"' + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16] + '"'
        if if_none_match:
            candidates = [part.strip() for part in if_none_match.split(",")]
            if "*" in candidates or etag in candidates:
                return None, etag, total, True

        objects, _ = ObjectRepository.list_chunk(
            db, project_id, flt, page=page, page_size=page_size
        )
        outs = _to_outs(db, objects)
        next_since = max((obj.updated_at for obj in objects), default=parsed_since)
        chunk = ObjectChunkOut(
            items=outs,
            page=page,
            page_size=page_size,
            total=total,
            next_since=next_since,
        )
        if cache_key is not None:
            cache_set(
                cache_key,
                json.dumps(
                    {
                        "chunk": chunk.model_dump(mode="json"),
                        "etag": etag,
                        "total": total,
                    },
                    ensure_ascii=False,
                ),
                PROJECT_CHUNK_CACHE_TTL,
            )
        return chunk, etag, total, False

    # ---- 8.2 创建 ----

    @staticmethod
    def create_object(
        db: Session,
        user: User,
        project_id: uuid.UUID,
        payload: ObjectCreateRequest,
        *,
        preset_id: uuid.UUID | None = None,
        commit: bool = True,
        allow_connector_type: bool = False,
    ) -> ObjectOut:
        project = ProjectRepository.get(db, project_id)
        if project is None:
            raise NotFound("项目不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        return ObjectService._create_impl(
            db,
            user,
            project_id,
            payload,
            preset_id=preset_id,
            commit=commit,
            allow_connector_type=allow_connector_type,
        )

    @staticmethod
    def _create_impl(
        db: Session,
        user: User,
        project_id: uuid.UUID,
        payload: ObjectCreateRequest,
        *,
        preset_id: uuid.UUID | None = None,
        commit: bool = True,
        allow_connector_type: bool = False,
    ) -> ObjectOut:
        object_type = ObjectTypeRepository.get(db, payload.object_type_id)
        if object_type is None:
            raise NotFound("对象类型不存在")
        if object_type.project_id not in (None, project_id):
            raise ValidationFailed("对象类型不属于该项目")
        if object_type.code == "connector" and not allow_connector_type:
            raise ValidationFailed("连接器请通过 10.5 接口创建（需楼层落点约束）")
        allowed = _allowed_types(object_type.geometry_kind)

        if payload.layer_id is not None:
            _validate_layer(db, project_id, payload.layer_id)
        if payload.region_id is not None:
            _validate_region(db, project_id, payload.region_id)
        if payload.parent_id is not None:
            _validate_parent(db, project_id, payload.parent_id)

        if payload.floor_id is not None:
            floor = _load_floor(db, project_id, payload.floor_id)
            if payload.geometry is not None:
                raise GeometryInvalid("室内对象请使用 local_geometry")
            if payload.local_geometry is None:
                raise GeometryInvalid("室内对象必须提供 local_geometry")
            local_wkt: WKTElement | None = geojson_to_wkt(
                payload.local_geometry, allowed_types=allowed, srid=0
            )
            geom_wkt: WKTElement = _derive_indoor_geom(floor, local_wkt)
        else:
            if payload.local_geometry is not None:
                raise GeometryInvalid("室外对象不能使用 local_geometry")
            if payload.geometry is None:
                raise GeometryInvalid("室外对象必须提供 geometry")
            geom_wkt = geojson_to_wkt(payload.geometry, allowed_types=allowed, srid=4326)
            local_wkt = None

        attrs = _validate_custom_attributes(
            db, object_type.id, payload.custom_attributes, payload.attributes_bypass
        )
        code = _professional_code(object_type)

        if preset_id is not None and db.get(MapObject, preset_id) is not None:
            raise ValidationFailed("对象 ID 已存在")

        kwargs: dict[str, Any] = {
            "project_id": project_id,
            "object_type_id": object_type.id,
            "layer_id": payload.layer_id,
            "region_id": payload.region_id,
            "parent_id": payload.parent_id,
            "name": payload.name,
            "description": payload.description,
            "geom": geom_wkt,
            "local_geom": local_wkt,
            "floor_id": payload.floor_id,
            "tags": list(payload.tags or []),
            "style": dict(payload.style or {}),
            "custom_attributes": attrs,
            "owner_id": user.id,
            "visibility": payload.visibility,
            "status": payload.status,
            "version": 1,
        }
        if preset_id is not None:
            kwargs["id"] = preset_id
        obj = MapObject(**kwargs)
        try:
            ObjectRepository.add(db, obj)
            db.flush()
            prof.create_professional(db, obj, code, payload.professional)
            db.flush()
            snapshot_pro = prof.snapshot_for_object(db, obj, code)
            data = build_snapshot(obj, professional=snapshot_pro)
            ObjectVersionRepository.add(
                db,
                ObjectVersion(
                    object_id=obj.id, version=1, data=data, created_by=user.id
                ),
            )
            EditLogRepository.add(
                db,
                EditLog(
                    object_id=obj.id,
                    user_id=user.id,
                    action=EditAction.CREATE.value,
                    old_version=None,
                    new_version=1,
                    summary={"created": True},
                ),
            )
            if commit:
                db.commit()
            else:
                db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ValidationFailed("对象创建失败：关联数据不存在或约束冲突") from exc
        except Exception:
            db.rollback()
            raise
        invalidate_object_write_caches(db, project_id, [obj])
        return _object_out(db, obj)

    # ---- 8.3 单对象 ----

    @staticmethod
    def get_object(db: Session, user: User, object_id: uuid.UUID) -> tuple[ObjectOut, str]:
        obj = ObjectRepository.get(db, object_id)
        if obj is None:
            raise NotFound("对象不存在")
        PermissionService.require_object(db, obj, user, PermissionLevel.VIEW.value)
        project = ProjectRepository.get(db, obj.project_id)
        cache_key: str | None = None
        if project is not None:
            if obj.visibility == Visibility.PRIVATE.value:
                cache_key = object_cache_key(str(user.id), str(obj.id))
            else:
                cache_key = group_object_cache_key(
                    str(project.workspace_id), str(obj.id)
                )
        if cache_key is not None:
            cached_raw = cache_get(cache_key)
            if cached_raw is not None:
                try:
                    cached_out = ObjectOut.model_validate_json(cached_raw)
                    return cached_out, f'"{cached_out.version}"'
                except Exception:  # noqa: BLE001 - 缓存损坏按 miss 回源
                    pass
        out = _object_out(db, obj)
        if cache_key is not None:
            cache_set(cache_key, out.model_dump_json(), OBJECT_CACHE_TTL)
        return out, f'"{obj.version}"'

    # ---- 8.4 更新 ----

    @staticmethod
    def update_object(
        db: Session,
        user: User,
        object_id: uuid.UUID,
        payload: ObjectUpdateRequest,
        *,
        lock_token: str | None = None,
        skip_lock_check: bool = False,
    ) -> ObjectOut:
        obj = ObjectRepository.get(db, object_id, for_update=True)
        if obj is None:
            raise NotFound("对象不存在")
        PermissionService.require_object(db, obj, user, PermissionLevel.EDIT.value)
        if not skip_lock_check:
            ObjectLockService.ensure_write_allowed(object_id, user.id, lock_token)
        return ObjectService._apply_update(db, user, obj, payload)

    @staticmethod
    def _apply_update(
        db: Session,
        user: User,
        obj: MapObject,
        payload: ObjectUpdateRequest,
        *,
        commit: bool = True,
    ) -> ObjectOut:
        mutable_fields = set(payload.model_fields_set) & _EDIT_FIELDS
        if obj.version != payload.expected_version:
            latest = _object_out(db, obj)
            latest_version = obj.version
            db.rollback()
            raise ObjectVersionConflict(
                details={
                    "latest_version": latest_version,
                    "latest_object": latest.model_dump(mode="json"),
                }
            )
        if not mutable_fields:
            return _object_out(db, obj)

        object_type = ObjectTypeRepository.get(db, obj.object_type_id, include_deleted=True)
        if object_type is None:
            raise NotFound("对象类型不存在")
        allowed = _allowed_types(object_type.geometry_kind)
        code = _professional_code(object_type)
        if object_type.code == "connector":
            guarded = mutable_fields & {"geometry", "local_geometry", "floor_id", "professional"}
            if guarded:
                raise ValidationFailed("连接器的位置/楼层请通过 10.6 接口修改")
        changed: set[str] = set()

        # ---- 前置校验（全部通过后才改写对象）----
        if "layer_id" in mutable_fields and payload.layer_id is not None:
            _validate_layer(db, obj.project_id, payload.layer_id)
        if "region_id" in mutable_fields and payload.region_id is not None:
            _validate_region(db, obj.project_id, payload.region_id)
        if "parent_id" in mutable_fields:
            _validate_parent(db, obj.project_id, payload.parent_id, self_id=obj.id)

        new_floor_id = payload.floor_id if "floor_id" in mutable_fields else obj.floor_id
        new_geom_wkt: WKTElement | None = None
        new_local_wkt: WKTElement | None = None
        clear_local = False
        if new_floor_id is not None:
            floor = _load_floor(db, obj.project_id, new_floor_id)
            if "geometry" in mutable_fields and payload.geometry is not None:
                raise GeometryInvalid("室内对象请使用 local_geometry")
            if "local_geometry" in mutable_fields:
                if payload.local_geometry is None:
                    raise GeometryInvalid("室内对象必须提供 local_geometry")
                new_local_wkt = geojson_to_wkt(
                    payload.local_geometry, allowed_types=allowed, srid=0
                )
                local_for_derive: Any = new_local_wkt
                changed.add("local_geometry")
            else:
                if obj.local_geom is None:
                    raise GeometryInvalid("室内对象必须提供 local_geometry")
                local_for_derive = obj.local_geom
            new_geom_wkt = _derive_indoor_geom(floor, local_for_derive)
            if "floor_id" in mutable_fields and payload.floor_id != obj.floor_id:
                changed.add("floor_id")
        else:
            if "local_geometry" in mutable_fields and payload.local_geometry is not None:
                raise GeometryInvalid("室外对象不能使用 local_geometry")
            if "geometry" in mutable_fields:
                if payload.geometry is None:
                    raise GeometryInvalid("室外对象必须提供 geometry")
                new_geom_wkt = geojson_to_wkt(
                    payload.geometry, allowed_types=allowed, srid=4326
                )
                changed.add("geometry")
            clear_local = obj.local_geom is not None
            if "floor_id" in mutable_fields and payload.floor_id != obj.floor_id:
                changed.add("floor_id")

        new_attrs: dict[str, Any] | None = None
        if "custom_attributes" in mutable_fields:
            new_attrs = _validate_custom_attributes(
                db,
                obj.object_type_id,
                payload.custom_attributes or {},
                payload.attributes_bypass,
            )
            if new_attrs != dict(obj.custom_attributes or {}):
                changed.add("custom_attributes")

        if "name" in mutable_fields and payload.name is not None and payload.name != obj.name:
            obj.name = payload.name
            changed.add("name")
        if "description" in mutable_fields and payload.description != obj.description:
            obj.description = payload.description
            changed.add("description")
        for field in ("layer_id", "region_id", "parent_id"):
            if field in mutable_fields:
                value = getattr(payload, field)
                if value != getattr(obj, field):
                    setattr(obj, field, value)
                    changed.add(field)
        if "tags" in mutable_fields:
            new_tags = list(payload.tags or [])
            if new_tags != list(obj.tags or []):
                obj.tags = new_tags
                changed.add("tags")
        if "style" in mutable_fields and payload.style is not None:
            new_style = dict(payload.style)
            if new_style != dict(obj.style or {}):
                obj.style = new_style
                changed.add("style")
        if "visibility" in mutable_fields and payload.visibility is not None:
            if payload.visibility != obj.visibility:
                obj.visibility = payload.visibility
                changed.add("visibility")
        if "status" in mutable_fields and payload.status is not None:
            if payload.status != obj.status:
                obj.status = payload.status
                changed.add("status")

        old_version = obj.version
        try:
            if new_geom_wkt is not None:
                obj.geom = new_geom_wkt
            if new_local_wkt is not None:
                obj.local_geom = new_local_wkt
            elif clear_local:
                obj.local_geom = None
            if "floor_id" in mutable_fields:
                obj.floor_id = payload.floor_id
            if new_attrs is not None:
                obj.custom_attributes = new_attrs
            prof_changed = prof.update_professional(db, obj, code, payload.professional)
            if prof_changed:
                changed.add("professional")
            if code in ("space", "door") and (
                new_geom_wkt is not None or "floor_id" in mutable_fields
            ):
                prof.sync_indoor_fields(db, obj, code)

            if not changed:
                # 提交无变化的显式写入（如室内派生几何重算），不递增版本不写审计
                prof.sync_indoor_fields(db, obj, code)
                if commit:
                    db.commit()
                else:
                    db.flush()
                return _object_out(db, obj)

            new_version = old_version + 1
            obj.version = new_version
            db.flush()
            snapshot_pro = prof.snapshot_for_object(db, obj, code)
            data = build_snapshot(obj, professional=snapshot_pro)
            ObjectVersionRepository.add(
                db,
                ObjectVersion(
                    object_id=obj.id,
                    version=new_version,
                    data=data,
                    created_by=user.id,
                ),
            )
            EditLogRepository.add(
                db,
                EditLog(
                    object_id=obj.id,
                    user_id=user.id,
                    action=EditAction.UPDATE.value,
                    old_version=old_version,
                    new_version=new_version,
                    summary={"changed": sorted(changed)},
                ),
            )
            if commit:
                db.commit()
            else:
                db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ValidationFailed("对象更新失败：关联数据不存在或约束冲突") from exc
        except Exception:
            db.rollback()
            raise
        db.refresh(obj)
        invalidate_object_write_caches(db, obj.project_id, [obj])
        return _object_out(db, obj)

    # ---- 8.5 删除 ----

    @staticmethod
    def delete_object(
        db: Session,
        user: User,
        object_id: uuid.UUID,
        *,
        lock_token: str | None = None,
        skip_lock_check: bool = False,
    ) -> None:
        obj = ObjectRepository.get(db, object_id, for_update=True)
        if obj is None:
            raise NotFound("对象不存在")
        PermissionService.require_object(db, obj, user, PermissionLevel.EDIT.value)
        if not skip_lock_check:
            ObjectLockService.ensure_write_allowed(object_id, user.id, lock_token)
        # 引用完整性守卫：建筑有楼层/连接器、空间被门/连接引用、任意对象有子对象时不可删
        check_object_deletable(db, obj)
        old_version = obj.version
        obj.deleted_at = datetime.now(UTC)
        EditLogRepository.add(
            db,
            EditLog(
                object_id=obj.id,
                user_id=user.id,
                action=EditAction.DELETE.value,
                old_version=old_version,
                new_version=None,
                summary={"deleted": True},
            ),
        )
        db.commit()
        invalidate_object_write_caches(db, obj.project_id, [obj])

    # ---- 8.6 版本历史 ----

    @staticmethod
    def list_history(db: Session, user: User, object_id: uuid.UUID) -> list[ObjectHistoryItem]:
        obj = ObjectRepository.get(db, object_id)
        if obj is None:
            raise NotFound("对象不存在")
        PermissionService.require_object(db, obj, user, PermissionLevel.VIEW.value)
        logs = EditLogRepository.list_for_object(db, object_id)
        return [
            ObjectHistoryItem(
                version=log.new_version if log.new_version is not None else log.old_version,
                user_id=log.user_id,
                action=log.action,
                summary=log.summary if isinstance(log.summary, dict) else None,
                created_at=log.created_at,
            )
            for log in logs
        ]

    # ---- 8.7 恢复到指定版本 ----

    @staticmethod
    def restore_object(
        db: Session,
        user: User,
        object_id: uuid.UUID,
        target_version: int,
        *,
        lock_token: str | None = None,
        skip_lock_check: bool = False,
    ) -> ObjectOut:
        obj = ObjectRepository.get(db, object_id, for_update=True)
        if obj is None:
            raise NotFound("对象不存在")
        PermissionService.require_object(db, obj, user, PermissionLevel.EDIT.value)
        if not skip_lock_check:
            ObjectLockService.ensure_write_allowed(object_id, user.id, lock_token)
        if target_version == obj.version:
            return _object_out(db, obj)
        if target_version > obj.version:
            raise NotFound("目标版本不存在")
        snapshot = ObjectVersionRepository.get(db, obj.id, target_version)
        if snapshot is None:
            raise NotFound("目标版本不存在")

        object_type = ObjectTypeRepository.get(db, obj.object_type_id, include_deleted=True)
        code = _professional_code(object_type)
        if object_type is not None and object_type.code == "connector":
            raise ValidationFailed("连接器不支持版本恢复，请通过 10.6 接口调整")
        old_version = obj.version
        try:
            apply_snapshot(obj, snapshot.data)
            if isinstance(snapshot.data, dict) and "professional" in snapshot.data:
                prof.restore_professional_snapshot(
                    db, obj, code, snapshot.data.get("professional")
                )
            if obj.floor_id is not None:
                floor = _load_floor(db, obj.project_id, obj.floor_id)
                if obj.local_geom is None:
                    raise ValueError("室内对象快照缺少 local_geometry")
                obj.geom = _derive_indoor_geom(floor, obj.local_geom)
            new_version = old_version + 1
            obj.version = new_version
            db.flush()
            snapshot_pro = prof.snapshot_for_object(db, obj, code)
            data = build_snapshot(obj, professional=snapshot_pro)
            ObjectVersionRepository.add(
                db,
                ObjectVersion(
                    object_id=obj.id,
                    version=new_version,
                    data=data,
                    created_by=user.id,
                ),
            )
            EditLogRepository.add(
                db,
                EditLog(
                    object_id=obj.id,
                    user_id=user.id,
                    action=EditAction.RESTORE.value,
                    old_version=old_version,
                    new_version=new_version,
                    summary={"target_version": target_version},
                ),
            )
            db.commit()
        except ValueError as exc:
            db.rollback()
            raise ValidationFailed("目标版本快照数据不合法") from exc
        except Exception:
            db.rollback()
            raise
        db.refresh(obj)
        invalidate_object_write_caches(db, obj.project_id, [obj])
        return _object_out(db, obj)
