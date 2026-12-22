"""室内模块服务：建筑、楼层与锚定、空间、门、同层连接与跨层连接器（接口 9.x、10.x）。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, cast

from fastapi import BackgroundTasks
from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from shapely.geometry import Point
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.exceptions import (
    ConnectionCrossFloor,
    ConnectorFloorMissing,
    GeometryInvalid,
    LevelIndexDuplicated,
    NotFound,
    ObjectVersionConflict,
    ResourceUnavailable,
    ValidationFailed,
)
from app.models.attachment import Attachment
from app.models.base import new_uuid
from app.models.enums import EditAction, ObjectStatus, PermissionLevel
from app.models.governance import EditLog, ObjectVersion
from app.models.indoor import Building, Connection, Connector, Floor
from app.models.map import MapObject, MapProject
from app.models.user import User
from app.repositories.indoor import (
    BuildingRepository,
    ConnectionRepository,
    ConnectorRepository,
    FloorRepository,
    SpaceRepository,
)
from app.repositories.object import ObjectRepository
from app.repositories.project import ProjectRepository
from app.repositories.versioning import EditLogRepository, ObjectVersionRepository
from app.schemas.indoor import (
    BuildingCreateRequest,
    BuildingOut,
    ConnectionCreateRequest,
    ConnectionOut,
    ConnectionUpdateRequest,
    ConnectorCreateRequest,
    ConnectorOut,
    ConnectorPosition,
    ConnectorUpdateRequest,
    DoorCreateRequest,
    FloorAnchorRequest,
    FloorCreateRequest,
    FloorOut,
    FloorUpdateRequest,
    SpaceCreateRequest,
    SpaceUpdateRequest,
    TaskAcceptedOut,
)
from app.schemas.object import ObjectCreateRequest, ObjectOut, ObjectUpdateRequest
from app.services import professional as prof
from app.services.cache_invalidation import (
    invalidate_nav_cache,
    invalidate_object_write_caches,
)
from app.services.object import ObjectService
from app.services.object_snapshot import build_snapshot
from app.services.permission import PermissionService
from app.services.platform_types import ensure_platform_type
from app.services.task import build_task_state, read_task_state, write_task_state
from app.spatial.anchor import affine_params, local_to_wgs84
from app.spatial.geometry import geojson_to_wkt

_IDENTITY_AFFINE: dict[str, float] = {
    "a": 1.0,
    "b": 0.0,
    "c": 0.0,
    "d": 0.0,
    "e": 1.0,
    "f": 0.0,
}
_BUILDING_GEOMETRY_TYPES = {"Polygon", "MultiPolygon", "Point"}
_CONNECTOR_DEFAULT_NAMES: dict[str, str] = {
    "stairs": "楼梯",
    "elevator": "电梯",
    "escalator": "扶梯",
    "ramp": "坡道",
}


# ---------------------------------------------------------------------------
# 通用辅助
# ---------------------------------------------------------------------------


def _load_project(db: Session, project_id: uuid.UUID) -> MapProject:
    project = ProjectRepository.get(db, project_id)
    if project is None:
        raise NotFound("项目不存在")
    return project


def _load_building_ctx(
    db: Session, building_id: uuid.UUID
) -> tuple[MapObject, Building, MapProject]:
    building = BuildingRepository.get(db, building_id)
    obj = ObjectRepository.get(db, building_id)
    if building is None or obj is None:
        raise NotFound("建筑不存在")
    project = _load_project(db, obj.project_id)
    return obj, building, project


def _load_floor_ctx(
    db: Session, floor_id: uuid.UUID
) -> tuple[Floor, MapObject, Building, MapProject]:
    floor = FloorRepository.get(db, floor_id)
    if floor is None:
        raise NotFound("楼层不存在")
    building = BuildingRepository.get(db, floor.building_id)
    building_obj = ObjectRepository.get(db, floor.building_id)
    if building is None or building_obj is None:
        raise NotFound("楼层所属建筑不存在")
    project = _load_project(db, building_obj.project_id)
    return floor, building_obj, building, project


def _normalize_anchor(raw: Any) -> dict[str, float]:
    try:
        a, b, c, d, e, f = affine_params(raw)
    except ValueError as exc:
        raise ValidationFailed(f"锚定参数不合法：{exc}") from exc
    return {"a": a, "b": b, "c": c, "d": d, "e": e, "f": f}


def _derive_point(floor: Floor, x: float, y: float) -> WKTElement:
    try:
        wgs = local_to_wgs84(floor.anchor, Point(x, y))
    except ValueError as exc:
        raise GeometryInvalid("楼层锚定配置无效，无法派生 WGS84 几何") from exc
    return WKTElement(Point(wgs.x, wgs.y).wkt, srid=4326)


def _floor_out(floor: Floor) -> FloorOut:
    return FloorOut(
        id=floor.id,
        building_id=floor.building_id,
        name=floor.name,
        level_index=floor.level_index,
        plane_size=floor.plane_size if isinstance(floor.plane_size, dict) else None,
        height_m=float(floor.height_m) if floor.height_m is not None else None,
        anchor=dict(floor.anchor) if isinstance(floor.anchor, dict) else {"value": floor.anchor},
        base_attachment_id=floor.base_attachment_id,
        version=floor.version,
        created_at=floor.created_at,
        updated_at=floor.updated_at,
    )


def _connection_out(connection: Connection) -> ConnectionOut:
    return ConnectionOut(
        id=connection.id,
        floor_id=connection.floor_id,
        space_a_id=connection.space_a_id,
        space_b_id=connection.space_b_id,
        connection_type=connection.connection_type,
        is_open=connection.is_open,
    )


def _connector_out(connector: Connector, obj: MapObject) -> ConnectorOut:
    raw_positions = connector.positions if isinstance(connector.positions, list) else []
    positions = [item for item in raw_positions if isinstance(item, dict)]
    if not positions and isinstance(connector.from_pos, dict):
        positions = [connector.from_pos]
        if isinstance(connector.to_pos, dict):
            positions.append(connector.to_pos)
    return ConnectorOut(
        id=connector.object_id,
        building_id=connector.building_id,
        name=obj.name,
        connector_type=connector.connector_type,
        floor_ids=list(connector.floor_ids or []),
        positions=positions,
        from_pos=connector.from_pos if isinstance(connector.from_pos, dict) else None,
        to_pos=connector.to_pos if isinstance(connector.to_pos, dict) else None,
        bidirectional=connector.bidirectional,
        is_open=connector.is_open,
        accessible=connector.accessible,
        access_restriction=connector.access_restriction,
        verified_status=connector.verified_status,
        version=obj.version,
    )


def _shift_connector_levels(
    db: Session, building_id: uuid.UUID, old_level: int, new_level: int
) -> None:
    """楼层 level_index 变更时同步引用它的跨层连接器（floor_ids 与 positions）。"""
    for connector in ConnectorRepository.referencing_level(db, building_id, old_level):
        connector.floor_ids = [
            new_level if level == old_level else level for level in connector.floor_ids
        ]
        if isinstance(connector.positions, list):
            shifted: list[Any] = []
            for item in connector.positions:
                if isinstance(item, dict) and item.get("level_index") == old_level:
                    shifted.append({**item, "level_index": new_level})
                else:
                    shifted.append(item)
            connector.positions = shifted
        for attr in ("from_pos", "to_pos"):
            pos = getattr(connector, attr)
            if isinstance(pos, dict) and pos.get("level_index") == old_level:
                setattr(connector, attr, {**pos, "level_index": new_level})


def _normalize_pos(item: Any) -> dict[str, Any]:
    if isinstance(item, ConnectorPosition):
        return {"level_index": item.level_index, "x": float(item.x), "y": float(item.y)}
    if not isinstance(item, dict):
        raise ValidationFailed("positions 元素必须为 {level_index, x, y}")
    try:
        level = int(item["level_index"])
        x = float(item["x"])
        y = float(item["y"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValidationFailed("positions 元素必须为 {level_index, x, y}") from exc
    if not (x == x and y == y) or x in (float("inf"), float("-inf")) or y in (
        float("inf"),
        float("-inf"),
    ):
        raise ValidationFailed("positions 坐标必须为有限数值")
    return {"level_index": level, "x": x, "y": y}


def _normalize_connector_levels(
    db: Session,
    building_id: uuid.UUID,
    floor_ids: list[int],
    raw_positions: list[Any],
) -> tuple[list[int], list[dict[str, Any]]]:
    """校验 floor_ids 与 positions 一致、楼层存在，并按 floor_ids 顺序输出落点。"""
    if not floor_ids:
        raise ValidationFailed("floor_ids 不能为空")
    if len(set(floor_ids)) != len(floor_ids):
        raise ValidationFailed("floor_ids 不能重复")
    if len(set(floor_ids)) < 2:
        raise ValidationFailed("连接器至少连接 2 个楼层")

    positions = [_normalize_pos(item) for item in raw_positions]
    levels = [pos["level_index"] for pos in positions]
    if len(set(levels)) != len(levels) or set(levels) != set(floor_ids):
        raise ConnectorFloorMissing(
            details={"floor_ids": floor_ids, "position_levels": levels}
        )

    existing = {
        f.level_index for f in FloorRepository.list_for_building(db, building_id)
    }
    missing = [level for level in floor_ids if level not in existing]
    if missing:
        raise ConnectorFloorMissing(details={"missing_levels": missing})

    by_level = {pos["level_index"]: pos for pos in positions}
    return list(floor_ids), [by_level[level] for level in floor_ids]


def _validate_door_spaces(
    db: Session, floor_id: uuid.UUID, space_a_id: uuid.UUID | None, space_b_id: uuid.UUID | None
) -> None:
    if space_a_id is not None and space_b_id is not None and space_a_id == space_b_id:
        raise ValidationFailed("space_a_id 与 space_b_id 不能相同")
    for label, space_id in (("space_a_id", space_a_id), ("space_b_id", space_b_id)):
        if space_id is None:
            continue
        space = SpaceRepository.get_alive(db, space_id)
        if space is None or space.floor_id != floor_id:
            raise ValidationFailed(f"{label} 必须属于该楼层")


# ---------------------------------------------------------------------------
# 9.1 / 9.2 建筑
# ---------------------------------------------------------------------------


class BuildingService:
    @staticmethod
    def _building_out(db: Session, user: User, obj: MapObject, building: Building) -> BuildingOut:
        base, _ = ObjectService.get_object(db, user, obj.id)
        floors = [_floor_out(f) for f in FloorRepository.list_for_building(db, building.object_id)]
        return BuildingOut(**base.model_dump(), building_id=building.object_id, floors=floors)

    @staticmethod
    def create_building(
        db: Session, user: User, project_id: uuid.UUID, payload: BuildingCreateRequest
    ) -> BuildingOut:
        project = _load_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        object_type = ensure_platform_type(db, "building")
        # 建筑入口（building_entrance）走 8.2 以建筑子对象创建；随建筑创建一并确保平台类型可见
        ensure_platform_type(db, "building_entrance")

        if payload.geometry is not None:
            geom: object = geojson_to_wkt(
                payload.geometry, allowed_types=_BUILDING_GEOMETRY_TYPES, srid=4326
            )
        else:
            # 接口 9.1 geometry 可选：尚未绘制轮廓时存空几何占位（bbox 不命中）
            geom = WKTElement("POINT EMPTY", srid=4326)

        obj = MapObject(
            project_id=project_id,
            object_type_id=object_type.id,
            name=payload.name,
            description=payload.description,
            geom=geom,
            owner_id=user.id,
            visibility=payload.visibility,
            status=ObjectStatus.DRAFT.value,
            version=1,
        )
        try:
            ObjectRepository.add(db, obj)
            db.flush()
            building = Building(
                object_id=obj.id,
                building_type=payload.building_type,
                address=payload.address,
            )
            BuildingRepository.add(db, building)
            db.flush()
            snapshot = build_snapshot(
                obj, professional=prof.snapshot_for_object(db, obj, "building")
            )
            ObjectVersionRepository.add(
                db,
                ObjectVersion(
                    object_id=obj.id, version=1, data=snapshot, created_by=user.id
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
                    summary={"created": True, "kind": "building"},
                ),
            )
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ValidationFailed("建筑创建失败：关联数据不存在或约束冲突") from exc
        except Exception:
            db.rollback()
            raise
        invalidate_object_write_caches(db, project_id, [obj])
        return BuildingService._building_out(db, user, obj, building)

    @staticmethod
    def get_building(db: Session, user: User, building_id: uuid.UUID) -> BuildingOut:
        obj, building, _ = _load_building_ctx(db, building_id)
        return BuildingService._building_out(db, user, obj, building)


# ---------------------------------------------------------------------------
# 9.3 ~ 9.6 楼层与锚定
# ---------------------------------------------------------------------------


class FloorService:
    @staticmethod
    def create_floor(
        db: Session, user: User, building_id: uuid.UUID, payload: FloorCreateRequest
    ) -> FloorOut:
        _, _, project = _load_building_ctx(db, building_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        if FloorRepository.level_index_exists(db, building_id, payload.level_index):
            raise LevelIndexDuplicated(
                details={"building_id": str(building_id), "level_index": payload.level_index}
            )
        anchor = (
            _normalize_anchor(payload.anchor)
            if payload.anchor is not None
            else dict(_IDENTITY_AFFINE)
        )
        floor = Floor(
            building_id=building_id,
            name=payload.name,
            level_index=payload.level_index,
            plane_size=(
                payload.plane_size.model_dump(exclude_none=True)
                if payload.plane_size is not None
                else None
            ),
            height_m=payload.height_m,
            anchor=anchor,
            version=1,
        )
        try:
            FloorRepository.add(db, floor)
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise LevelIndexDuplicated(
                details={"building_id": str(building_id), "level_index": payload.level_index}
            ) from exc
        invalidate_nav_cache(building_id)
        return _floor_out(floor)

    @staticmethod
    def update_floor(
        db: Session, user: User, floor_id: uuid.UUID, payload: FloorUpdateRequest
    ) -> FloorOut:
        floor, _, _, project = _load_floor_ctx(db, floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        values: dict[str, Any] = {}
        if payload.name is not None:
            values["name"] = payload.name
        old_level = floor.level_index
        new_level: int | None = None
        if payload.level_index is not None and payload.level_index != floor.level_index:
            if FloorRepository.level_index_exists(
                db, floor.building_id, payload.level_index, exclude_id=floor.id
            ):
                raise LevelIndexDuplicated(
                    details={
                        "building_id": str(floor.building_id),
                        "level_index": payload.level_index,
                    }
                )
            new_level = payload.level_index
            values["level_index"] = payload.level_index
        if "plane_size" in payload.model_fields_set:
            values["plane_size"] = (
                payload.plane_size.model_dump(exclude_none=True)
                if payload.plane_size is not None
                else None
            )
        if "height_m" in payload.model_fields_set:
            values["height_m"] = payload.height_m
        if "base_attachment_id" in payload.model_fields_set:
            if payload.base_attachment_id is not None:
                attachment = db.get(Attachment, payload.base_attachment_id)
                if attachment is None or attachment.deleted_at is not None:
                    raise NotFound("附件不存在")
            values["base_attachment_id"] = payload.base_attachment_id

        if not values:
            if floor.version != payload.expected_version:
                db.rollback()
                raise ObjectVersionConflict(
                    details={
                        "resource": "floor",
                        "id": str(floor.id),
                        "latest_version": floor.version,
                    }
                )
            return _floor_out(floor)

        result = db.execute(
            update(Floor)
            .where(
                Floor.id == floor.id,
                Floor.version == payload.expected_version,
                Floor.deleted_at.is_(None),
            )
            .values(**values, version=Floor.version + 1, updated_at=func.now())
        )
        if int(getattr(result, "rowcount", 0) or 0) == 0:
            db.rollback()
            latest = FloorRepository.get(db, floor_id)
            if latest is None:
                raise NotFound("楼层不存在")
            raise ObjectVersionConflict(
                details={
                    "resource": "floor",
                    "id": str(latest.id),
                    "latest_version": latest.version,
                }
            )
        if new_level is not None:
            _shift_connector_levels(db, floor.building_id, old_level, new_level)
        db.commit()
        invalidate_nav_cache(floor.building_id)
        db.expire_all()
        fresh = FloorRepository.get(db, floor_id)
        if fresh is None:
            raise NotFound("楼层不存在")
        return _floor_out(fresh)

    @staticmethod
    def set_anchor(
        db: Session,
        user: User,
        floor_id: uuid.UUID,
        payload: FloorAnchorRequest,
        background_tasks: BackgroundTasks,
    ) -> TaskAcceptedOut:
        floor, _, _, project = _load_floor_ctx(db, floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        if payload.control_points is not None and len(payload.control_points) < 2:
            raise ValidationFailed("control_points 至少需要 2 个控制点")
        raw = payload.affine if payload.affine is not None else payload.control_points
        anchor = _normalize_anchor(raw)

        floor.anchor = anchor
        floor.version += 1
        floor.updated_at = datetime.now(UTC)
        task_id = str(new_uuid())
        db.commit()
        invalidate_nav_cache(floor.building_id)
        state = build_task_state(
            task_id,
            kind="floor_reanchor",
            user_id=user.id,
            project_id=project.id,
            extra={"floor_id": str(floor_id)},
        )
        if not write_task_state(task_id, state):
            raise ResourceUnavailable("任务状态存储暂不可用")
        background_tasks.add_task(
            recompute_floor_geoms, str(floor_id), task_id, str(user.id), str(project.id)
        )
        return TaskAcceptedOut(task_id=task_id)

    @staticmethod
    def delete_floor(db: Session, user: User, floor_id: uuid.UUID) -> None:
        floor, _, _, project = _load_floor_ctx(db, floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        object_count = FloorRepository.count_objects(db, floor_id)
        if object_count:
            raise ValidationFailed(
                "楼层下存在对象，无法删除", details={"objects": object_count}
            )
        connection_count = ConnectionRepository.count_for_floor(db, floor_id)
        if connection_count:
            raise ValidationFailed(
                "楼层下存在同层连接，无法删除", details={"connections": connection_count}
            )
        connectors = ConnectorRepository.referencing_level(
            db, floor.building_id, floor.level_index
        )
        if connectors:
            raise ValidationFailed(
                "跨楼层连接器引用了该楼层，无法删除",
                details={"connectors": [str(c.object_id) for c in connectors]},
            )

        # 软删楼层的 level_index 移入墓碑区间（<= -1000），释放原序号给重建楼层
        floor.level_index = FloorRepository.next_tombstone_level_index(db, floor.building_id)
        floor.deleted_at = datetime.now(UTC)
        floor.updated_at = datetime.now(UTC)
        db.commit()
        invalidate_nav_cache(floor.building_id)


def recompute_floor_geoms(
    floor_id: str, task_id: str, user_id: str, project_id: str
) -> None:
    """后台任务（9.5）：楼层锚定变更后重算该层对象的派生 WGS84 geom（不改 version）。"""
    db = SessionLocal()
    state = read_task_state(task_id) or build_task_state(
        task_id,
        kind="floor_reanchor",
        user_id=user_id,
        project_id=project_id,
        extra={"floor_id": floor_id},
    )
    state.update(status="running", progress=10, error=None)
    write_task_state(task_id, state)
    try:
        floor = FloorRepository.get(db, uuid.UUID(floor_id))
        if floor is None:
            state.update(status="done", progress=100, result={"updated": 0}, error=None)
            return
        objects = db.scalars(
            select(MapObject).where(
                MapObject.floor_id == floor.id,
                MapObject.deleted_at.is_(None),
                MapObject.local_geom.is_not(None),
            )
        ).all()
        for obj in objects:
            local_shape = to_shape(cast("WKBElement | WKTElement", obj.local_geom))
            transformed = local_to_wgs84(floor.anchor, local_shape)
            obj.geom = WKTElement(transformed.wkt, srid=4326)
        db.commit()
        if objects:
            invalidate_object_write_caches(db, uuid.UUID(project_id), list(objects))
        state.update(
            status="done", progress=100, result={"updated": len(objects)}, error=None
        )
    except Exception:  # noqa: BLE001 - 后台任务不向调用方抛错
        db.rollback()
        state.update(
            status="failed", progress=100, result=None, error="楼层锚定重算失败"
        )
    finally:
        db.close()
        write_task_state(task_id, state)


# ---------------------------------------------------------------------------
# 10.1 / 10.2 室内空间
# ---------------------------------------------------------------------------


class SpaceService:
    @staticmethod
    def create_space(
        db: Session, user: User, floor_id: uuid.UUID, payload: SpaceCreateRequest
    ) -> ObjectOut:
        floor, _, _, project = _load_floor_ctx(db, floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        object_type = ensure_platform_type(db, "space")
        request = ObjectCreateRequest(
            object_type_id=object_type.id,
            name=payload.name,
            floor_id=floor.id,
            local_geometry=payload.local_geometry,
            professional={"space": {"space_type": payload.space_type}},
        )
        return ObjectService.create_object(db, user, project.id, request)

    @staticmethod
    def update_space(
        db: Session,
        user: User,
        space_id: uuid.UUID,
        payload: SpaceUpdateRequest,
        *,
        lock_token: str | None = None,
    ) -> ObjectOut:
        space = SpaceRepository.get_alive(db, space_id)
        if space is None:
            raise NotFound("空间不存在")
        fields: dict[str, Any] = {}
        if payload.name is not None:
            fields["name"] = payload.name
        if payload.space_type is not None:
            fields["professional"] = {"space": {"space_type": payload.space_type}}
        if "local_geometry" in payload.model_fields_set:
            if payload.local_geometry is None:
                raise GeometryInvalid("空间的 local_geometry 不能为空")
            fields["local_geometry"] = payload.local_geometry
        request = ObjectUpdateRequest(expected_version=payload.expected_version, **fields)
        return ObjectService.update_object(
            db, user, space.object_id, request, lock_token=lock_token
        )


# ---------------------------------------------------------------------------
# 10.3 门
# ---------------------------------------------------------------------------


class DoorService:
    @staticmethod
    def create_door(
        db: Session, user: User, floor_id: uuid.UUID, payload: DoorCreateRequest
    ) -> ObjectOut:
        floor, _, _, project = _load_floor_ctx(db, floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        _validate_door_spaces(db, floor.id, payload.space_a_id, payload.space_b_id)
        object_type = ensure_platform_type(db, "door")
        name = payload.name or ("入口" if payload.is_entrance else "门")
        request = ObjectCreateRequest(
            object_type_id=object_type.id,
            name=name,
            floor_id=floor.id,
            local_geometry=payload.local_geometry,
            professional={
                "door": {
                    "space_a_id": payload.space_a_id,
                    "space_b_id": payload.space_b_id,
                    "is_entrance": payload.is_entrance,
                    "opening_status": payload.opening_status,
                }
            },
        )
        return ObjectService.create_object(db, user, project.id, request)


# ---------------------------------------------------------------------------
# 10.4 同层连接
# ---------------------------------------------------------------------------


class ConnectionService:
    @staticmethod
    def create_connection(
        db: Session, user: User, floor_id: uuid.UUID, payload: ConnectionCreateRequest
    ) -> ConnectionOut:
        floor, _, _, project = _load_floor_ctx(db, floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        if payload.space_a_id == payload.space_b_id:
            raise ValidationFailed("同层连接的两端不能是同一个空间")

        for label, space_id in (
            ("space_a_id", payload.space_a_id),
            ("space_b_id", payload.space_b_id),
        ):
            space = SpaceRepository.get_alive(db, space_id)
            if space is None:
                raise NotFound(f"{label} 指定的空间不存在")
            if space.floor_id != floor.id:
                raise ConnectionCrossFloor(
                    details={
                        "space_id": str(space_id),
                        "floor_id": str(space.floor_id),
                        "expected_floor_id": str(floor.id),
                    }
                )
        if ConnectionRepository.exists_between(
            db, floor.id, payload.space_a_id, payload.space_b_id
        ):
            raise ValidationFailed("该同层连接已存在")

        connection = Connection(
            floor_id=floor.id,
            space_a_id=payload.space_a_id,
            space_b_id=payload.space_b_id,
            connection_type=payload.connection_type,
            is_open=payload.is_open,
        )
        ConnectionRepository.add(db, connection)
        db.commit()
        invalidate_nav_cache(floor.building_id)
        return _connection_out(connection)

    @staticmethod
    def list_connections(
        db: Session, user: User, floor_id: uuid.UUID
    ) -> list[ConnectionOut]:
        _, _, _, project = _load_floor_ctx(db, floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.VIEW.value)
        return [
            _connection_out(c) for c in ConnectionRepository.list_for_floor(db, floor_id)
        ]

    @staticmethod
    def update_connection(
        db: Session, user: User, connection_id: uuid.UUID, payload: ConnectionUpdateRequest
    ) -> ConnectionOut:
        connection = ConnectionRepository.get(db, connection_id)
        if connection is None:
            raise NotFound("连接不存在")
        floor, _, _, project = _load_floor_ctx(db, connection.floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        if payload.is_open is not None:
            connection.is_open = payload.is_open
        db.commit()
        invalidate_nav_cache(floor.building_id)
        return _connection_out(connection)

    @staticmethod
    def delete_connection(db: Session, user: User, connection_id: uuid.UUID) -> None:
        connection = ConnectionRepository.get(db, connection_id)
        if connection is None:
            raise NotFound("连接不存在")
        floor, _, _, project = _load_floor_ctx(db, connection.floor_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        db.delete(connection)
        db.commit()
        invalidate_nav_cache(floor.building_id)


# ---------------------------------------------------------------------------
# 10.5 / 10.6 跨层连接器
# ---------------------------------------------------------------------------


class ConnectorService:
    @staticmethod
    def create_connector(
        db: Session, user: User, building_id: uuid.UUID, payload: ConnectorCreateRequest
    ) -> ConnectorOut:
        _, _, project = _load_building_ctx(db, building_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        floor_ids, positions = _normalize_connector_levels(
            db, building_id, list(payload.floor_ids), list(payload.positions)
        )
        first_level = positions[0]["level_index"]
        first_floor = FloorRepository.get_by_level(db, building_id, first_level)
        if first_floor is None:
            raise ConnectorFloorMissing(details={"missing_levels": [first_level]})
        point_wkt = _derive_point(first_floor, positions[0]["x"], positions[0]["y"])
        point = to_shape(point_wkt)
        geometry = {"type": "Point", "coordinates": [point.x, point.y]}

        object_type = ensure_platform_type(db, "connector")
        name = payload.name or _CONNECTOR_DEFAULT_NAMES[payload.connector_type]
        request = ObjectCreateRequest(
            object_type_id=object_type.id,
            name=name,
            geometry=geometry,
        )
        out = ObjectService.create_object(
            db,
            user,
            project.id,
            request,
            commit=False,
            allow_connector_type=True,
        )

        connector = Connector(
            object_id=out.id,
            building_id=building_id,
            connector_type=payload.connector_type,
            floor_ids=floor_ids,
            positions=positions,
            from_pos=positions[0],
            to_pos=positions[-1],
            bidirectional=payload.bidirectional,
            is_open=payload.is_open,
            accessible=payload.accessible,
            access_restriction=payload.access_restriction,
            verified_status=payload.verified_status,
        )
        ConnectorRepository.add(db, connector)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ValidationFailed("连接器创建失败：关联数据不存在或约束冲突") from exc
        db.expire_all()
        fresh_connector = ConnectorRepository.get(db, out.id)
        fresh_obj = ObjectRepository.get(db, out.id)
        if fresh_connector is None or fresh_obj is None:
            raise NotFound("连接器不存在")
        invalidate_object_write_caches(db, project.id, [fresh_obj])
        return _connector_out(fresh_connector, fresh_obj)

    @staticmethod
    def list_connectors(
        db: Session, user: User, building_id: uuid.UUID
    ) -> list[ConnectorOut]:
        """列出建筑下未软删对象的跨层连接器（权限跟随建筑 view）。"""
        building_obj, _, _ = _load_building_ctx(db, building_id)
        PermissionService.require_object(
            db, building_obj, user, PermissionLevel.VIEW.value
        )
        connectors = ConnectorRepository.list_for_building(db, building_id)
        if not connectors:
            return []
        objects = db.scalars(
            select(MapObject).where(
                MapObject.id.in_([connector.object_id for connector in connectors]),
                MapObject.deleted_at.is_(None),
            )
        ).all()
        objects_by_id = {obj.id: obj for obj in objects}
        result = [
            _connector_out(connector, objects_by_id[connector.object_id])
            for connector in connectors
            if connector.object_id in objects_by_id
        ]
        result.sort(key=lambda item: (item.name, str(item.id)))
        return result

    @staticmethod
    def update_connector(
        db: Session, user: User, connector_id: uuid.UUID, payload: ConnectorUpdateRequest
    ) -> ConnectorOut:
        connector = ConnectorRepository.get(db, connector_id)
        obj = ObjectRepository.get(db, connector_id)
        if connector is None or obj is None:
            raise NotFound("连接器不存在")
        _, _, project = _load_building_ctx(db, connector.building_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        conn_changes: dict[str, Any] = {}
        map_changes: dict[str, Any] = {}
        if payload.connector_type is not None:
            conn_changes["connector_type"] = payload.connector_type
        if payload.bidirectional is not None:
            conn_changes["bidirectional"] = payload.bidirectional
        if payload.is_open is not None:
            conn_changes["is_open"] = payload.is_open
        if payload.accessible is not None:
            conn_changes["accessible"] = payload.accessible
        if "access_restriction" in payload.model_fields_set:
            conn_changes["access_restriction"] = payload.access_restriction
        if payload.verified_status is not None:
            conn_changes["verified_status"] = payload.verified_status
        if payload.name is not None:
            map_changes["name"] = payload.name

        if payload.floor_ids is not None or payload.positions is not None:
            raw_floor_ids = (
                list(payload.floor_ids)
                if payload.floor_ids is not None
                else list(connector.floor_ids or [])
            )
            if payload.positions is not None:
                raw_positions: list[Any] = list(payload.positions)
            else:
                stored = connector.positions if isinstance(connector.positions, list) else []
                raw_positions = [item for item in stored if isinstance(item, dict)]
            floor_ids, positions = _normalize_connector_levels(
                db, connector.building_id, raw_floor_ids, raw_positions
            )
            first_floor = FloorRepository.get_by_level(
                db, connector.building_id, positions[0]["level_index"]
            )
            if first_floor is None:
                raise ConnectorFloorMissing(
                    details={"missing_levels": [positions[0]["level_index"]]}
                )
            map_changes["geom"] = _derive_point(
                first_floor, positions[0]["x"], positions[0]["y"]
            )
            conn_changes["floor_ids"] = floor_ids
            conn_changes["positions"] = positions
            conn_changes["from_pos"] = positions[0]
            conn_changes["to_pos"] = positions[-1]

        if not conn_changes and not map_changes:
            if obj.version != payload.expected_version:
                db.rollback()
                raise ObjectVersionConflict(details={"latest_version": obj.version})
            return _connector_out(connector, obj)

        result = db.execute(
            update(MapObject)
            .where(
                MapObject.id == obj.id,
                MapObject.version == payload.expected_version,
                MapObject.deleted_at.is_(None),
            )
            .values(version=MapObject.version + 1, updated_at=func.now(), **map_changes)
        )
        if int(getattr(result, "rowcount", 0) or 0) == 0:
            db.rollback()
            latest = ObjectRepository.get(db, obj.id)
            raise ObjectVersionConflict(
                details={"latest_version": latest.version if latest is not None else None}
            )
        if conn_changes:
            db.execute(
                update(Connector)
                .where(Connector.object_id == connector.object_id)
                .values(**conn_changes)
            )
        db.commit()
        db.expire_all()
        fresh_connector = ConnectorRepository.get(db, connector.object_id)
        fresh_obj = ObjectRepository.get(db, connector.object_id)
        if fresh_connector is None or fresh_obj is None:
            raise NotFound("连接器不存在")
        invalidate_object_write_caches(db, project.id, [fresh_obj])
        return _connector_out(fresh_connector, fresh_obj)
