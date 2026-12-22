"""专业属性服务：roads / buildings / spaces / doors 的校验、读写与快照（接口 8.x professional）。"""

from __future__ import annotations

import uuid
from typing import Any, cast

from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import ValidationFailed
from app.models.enums import (
    OpeningStatus,
    RoadDirection,
    VerificationStatus,
)
from app.models.indoor import Building, Door, Space
from app.models.map import MapObject, ObjectType, Road
from app.schemas.professional import (
    BuildingProfessionalFields,
    DoorProfessionalFields,
    RoadProfessionalFields,
    SpaceProfessionalFields,
)

PROFESSIONAL_MODELS: dict[str, Any] = {
    "road": Road,
    "building": Building,
    "space": Space,
    "door": Door,
}

_FIELD_MODELS: dict[str, type[BaseModel]] = {
    "road": RoadProfessionalFields,
    "building": BuildingProfessionalFields,
    "space": SpaceProfessionalFields,
    "door": DoorProfessionalFields,
}


def _num(value: Any) -> float | None:
    return None if value is None else float(value)


def _errors(exc: ValidationError) -> list[dict[str, Any]]:
    return [
        {"loc": [str(x) for x in err.get("loc", [])], "msg": err.get("msg", "")}
        for err in exc.errors()
    ]


def _validate_fields(code: str, data: dict[str, Any]) -> dict[str, Any]:
    model_cls = _FIELD_MODELS[code]
    try:
        parsed = model_cls.model_validate(data)
    except ValidationError as exc:
        raise ValidationFailed("专业属性校验失败", details={"errors": _errors(exc)}) from exc
    return parsed.model_dump(exclude_unset=True)


def _section(code: str | None, professional: object) -> dict[str, Any]:
    """从 payload.professional 中取出当前对象类型对应的专业段。"""
    if professional is None:
        return {}
    if not isinstance(professional, dict):
        raise ValidationFailed("professional 必须为对象")
    if not professional:
        return {}
    if code is None:
        raise ValidationFailed("该对象类型没有专业属性")
    extra = [key for key in professional if key != code]
    if extra:
        raise ValidationFailed(f"professional 与对象类型不匹配，期望键 {code}")
    section = professional.get(code)
    if section is None:
        return {}
    if not isinstance(section, dict):
        raise ValidationFailed("professional 内容必须为对象")
    return section


def polygon_area(local_geom: object | None) -> float | None:
    if local_geom is None:
        return None
    geom = to_shape(cast("WKBElement | WKTElement", local_geom))
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return round(float(geom.area), 2)
    return None


def _validate_space_refs(
    db: Session, fields: dict[str, Any], floor_id: uuid.UUID | None = None
) -> None:
    """门的 space_a/space_b 必须存在且（若给出 floor_id）与门位于同一楼层。"""
    for key in ("space_a_id", "space_b_id"):
        value = fields.get(key)
        if value is None:
            continue
        ref = db.get(MapObject, value)
        space = db.get(Space, value)
        if space is None or ref is None or ref.deleted_at is not None:
            raise ValidationFailed(f"{key} 指定的空间不存在")
        if floor_id is not None and space.floor_id != floor_id:
            raise ValidationFailed(f"{key} 指定的空间必须与门位于同一楼层")


def _serialize_row(code: str, row: Any) -> dict[str, Any]:
    if code == "road":
        return {
            "road_class": row.road_class,
            "surface": row.surface,
            "width_m": _num(row.width_m),
            "slope_pct": _num(row.slope_pct),
            "access_mode": row.access_mode,
            "vehicle_limit": row.vehicle_limit,
            "height_limit_m": _num(row.height_limit_m),
            "weight_limit_t": _num(row.weight_limit_t),
            "direction": row.direction,
            "node_refs": row.node_refs,
            "data_source": row.data_source,
            "verified_status": row.verified_status,
        }
    if code == "building":
        return {"building_type": row.building_type, "address": row.address}
    if code == "space":
        return {
            "floor_id": str(row.floor_id),
            "space_type": row.space_type,
            "area_m2": _num(row.area_m2),
        }
    return {
        "floor_id": str(row.floor_id),
        "space_a_id": str(row.space_a_id) if row.space_a_id else None,
        "space_b_id": str(row.space_b_id) if row.space_b_id else None,
        "is_entrance": bool(row.is_entrance),
        "opening_status": row.opening_status,
    }


def _road_defaults(fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "road_class": fields.get("road_class"),
        "surface": fields.get("surface"),
        "width_m": fields.get("width_m"),
        "slope_pct": fields.get("slope_pct"),
        "access_mode": fields.get("access_mode"),
        "vehicle_limit": fields.get("vehicle_limit"),
        "height_limit_m": fields.get("height_limit_m"),
        "weight_limit_t": fields.get("weight_limit_t"),
        "direction": fields.get("direction") or RoadDirection.TWO_WAY.value,
        "node_refs": fields.get("node_refs"),
        "data_source": fields.get("data_source") or "user",
        "verified_status": fields.get("verified_status")
        or VerificationStatus.UNVERIFIED.value,
    }


def create_professional(
    db: Session, obj: MapObject, code: str | None, professional: object
) -> None:
    """创建对象时同事务写入对应专业表（无专业表类型传 professional 报错）。"""
    section = _section(code, professional)
    if code is None:
        return
    fields = _validate_fields(code, section)
    if code == "road":
        if not fields.get("road_class"):
            raise ValidationFailed("road 专业属性缺少 road_class")
        db.add(Road(object_id=obj.id, **_road_defaults(fields)))
    elif code == "building":
        db.add(
            Building(
                object_id=obj.id,
                building_type=fields.get("building_type"),
                address=fields.get("address"),
            )
        )
    elif code == "space":
        if obj.floor_id is None:
            raise ValidationFailed("space 对象必须设置 floor_id（室内对象）")
        space_type = fields.get("space_type")
        if not space_type:
            raise ValidationFailed("space 专业属性缺少 space_type")
        area = polygon_area(obj.local_geom)
        if area is None:
            area = fields.get("area_m2")
        db.add(
            Space(
                object_id=obj.id,
                floor_id=obj.floor_id,
                space_type=space_type,
                area_m2=area,
            )
        )
    elif code == "door":
        if obj.floor_id is None:
            raise ValidationFailed("door 对象必须设置 floor_id（室内对象）")
        _validate_space_refs(db, fields, obj.floor_id)
        db.add(
            Door(
                object_id=obj.id,
                floor_id=obj.floor_id,
                space_a_id=fields.get("space_a_id"),
                space_b_id=fields.get("space_b_id"),
                is_entrance=bool(fields.get("is_entrance") or False),
                opening_status=fields.get("opening_status")
                or OpeningStatus.UNKNOWN.value,
            )
        )


def update_professional(
    db: Session, obj: MapObject, code: str | None, professional: object
) -> bool:
    """PATCH 时更新专业属性（部分字段）；返回是否发生处理。"""
    if professional is None:
        return False
    section = _section(code, professional)
    if code is None or not section:
        return False
    fields = _validate_fields(code, section)
    row = db.get(PROFESSIONAL_MODELS[code], obj.id)

    if code == "road":
        if "road_class" in fields and not fields["road_class"]:
            raise ValidationFailed("road_class 不能为空")
        if row is None:
            if not fields.get("road_class"):
                raise ValidationFailed("road 专业属性缺少 road_class")
            db.add(Road(object_id=obj.id, **_road_defaults(fields)))
            return True
        for key, value in fields.items():
            setattr(row, key, value)
        return True

    if code == "building":
        if row is None:
            db.add(
                Building(
                    object_id=obj.id,
                    building_type=fields.get("building_type"),
                    address=fields.get("address"),
                )
            )
            return True
        for key, value in fields.items():
            setattr(row, key, value)
        return True

    if code == "space":
        if obj.floor_id is None:
            raise ValidationFailed("space 对象必须设置 floor_id（室内对象）")
        if "space_type" in fields and not fields["space_type"]:
            raise ValidationFailed("space_type 不能为空")
        if row is None:
            space_type = fields.get("space_type")
            if not space_type:
                raise ValidationFailed("space 专业属性缺少 space_type")
            area = polygon_area(obj.local_geom)
            if area is None:
                area = fields.get("area_m2")
            db.add(
                Space(
                    object_id=obj.id,
                    floor_id=obj.floor_id,
                    space_type=space_type,
                    area_m2=area,
                )
            )
            return True
        if "space_type" in fields:
            row.space_type = fields["space_type"]
        row.floor_id = obj.floor_id
        area = polygon_area(obj.local_geom)
        if area is not None:
            row.area_m2 = area
        elif "area_m2" in fields:
            row.area_m2 = fields["area_m2"]
        return True

    # door
    if obj.floor_id is None:
        raise ValidationFailed("door 对象必须设置 floor_id（室内对象）")
    _validate_space_refs(db, fields, obj.floor_id)
    if row is None:
        db.add(
            Door(
                object_id=obj.id,
                floor_id=obj.floor_id,
                space_a_id=fields.get("space_a_id"),
                space_b_id=fields.get("space_b_id"),
                is_entrance=bool(fields.get("is_entrance") or False),
                opening_status=fields.get("opening_status")
                or OpeningStatus.UNKNOWN.value,
            )
        )
        return True
    row.floor_id = obj.floor_id
    for key, value in fields.items():
        setattr(row, key, value)
    return True


def sync_indoor_fields(db: Session, obj: MapObject, code: str | None) -> None:
    """室内对象的 floor_id/local_geom 变化后同步 space/door 专业行。"""
    if code == "space":
        row = db.get(Space, obj.id)
        if row is not None:
            if obj.floor_id is not None:
                row.floor_id = obj.floor_id
            area = polygon_area(obj.local_geom)
            if area is not None:
                row.area_m2 = area
    elif code == "door":
        row_door = db.get(Door, obj.id)
        if row_door is not None and obj.floor_id is not None:
            row_door.floor_id = obj.floor_id


def serialize_many(
    db: Session, objects: list[MapObject]
) -> dict[uuid.UUID, dict[str, Any] | None]:
    """批量组装对象响应中的 professional 子对象（{code: {...}} 或 None）。"""
    if not objects:
        return {}
    type_ids = {obj.object_type_id for obj in objects}
    code_by_type = dict(
        db.execute(
            select(ObjectType.id, ObjectType.code).where(ObjectType.id.in_(type_ids))
        ).all()
    )
    ids_by_code: dict[str, list[uuid.UUID]] = {}
    for obj in objects:
        code = code_by_type.get(obj.object_type_id)
        if code in PROFESSIONAL_MODELS:
            ids_by_code.setdefault(code, []).append(obj.id)

    rows_by_code: dict[str, dict[uuid.UUID, Any]] = {}
    for code, ids in ids_by_code.items():
        model = PROFESSIONAL_MODELS[code]
        rows = db.scalars(select(model).where(model.object_id.in_(ids))).all()
        rows_by_code[code] = {row.object_id: row for row in rows}

    result: dict[uuid.UUID, dict[str, Any] | None] = {}
    for obj in objects:
        code = code_by_type.get(obj.object_type_id)
        if code not in PROFESSIONAL_MODELS:
            result[obj.id] = None
            continue
        row = rows_by_code.get(code, {}).get(obj.id)
        result[obj.id] = {code: _serialize_row(code, row)} if row is not None else None
    return result


def snapshot_for_object(db: Session, obj: MapObject, code: str | None) -> dict[str, Any] | None:
    if code not in PROFESSIONAL_MODELS:
        return None
    row = db.get(PROFESSIONAL_MODELS[code], obj.id)
    if row is None:
        return None
    return {code: _serialize_row(code, row)}


def restore_professional_snapshot(
    db: Session, obj: MapObject, code: str | None, payload: object
) -> None:
    """按对象快照恢复专业行；快照非法抛 ValueError（供回滚计入 conflicts）。"""
    if code not in PROFESSIONAL_MODELS or payload is None:
        return
    if not isinstance(payload, dict) or not isinstance(payload.get(code), dict):
        raise ValueError("专业属性快照格式错误")
    model_cls = _FIELD_MODELS[code]
    try:
        parsed = model_cls.model_validate(payload[code])
    except ValidationError as exc:
        raise ValueError(f"专业属性快照不合法: {exc}") from exc
    fields = parsed.model_dump()
    row = db.get(PROFESSIONAL_MODELS[code], obj.id)

    if code == "road":
        if not fields.get("road_class"):
            raise ValueError("road 快照缺少 road_class")
        values = _road_defaults(fields)
        if row is None:
            db.add(Road(object_id=obj.id, **values))
        else:
            for key, value in values.items():
                setattr(row, key, value)
    elif code == "building":
        if row is None:
            db.add(
                Building(
                    object_id=obj.id,
                    building_type=fields.get("building_type"),
                    address=fields.get("address"),
                )
            )
        else:
            row.building_type = fields.get("building_type")
            row.address = fields.get("address")
    elif code == "space":
        if obj.floor_id is None or not fields.get("space_type"):
            raise ValueError("space 快照缺少必要字段")
        area = fields.get("area_m2")
        if area is None:
            area = polygon_area(obj.local_geom)
        if row is None:
            db.add(
                Space(
                    object_id=obj.id,
                    floor_id=obj.floor_id,
                    space_type=fields["space_type"],
                    area_m2=area,
                )
            )
        else:
            row.floor_id = obj.floor_id
            row.space_type = fields["space_type"]
            row.area_m2 = area
    else:
        if obj.floor_id is None:
            raise ValueError("door 快照缺少楼层")
        for key in ("space_a_id", "space_b_id"):
            sid = fields.get(key)
            if sid is None:
                continue
            space = db.get(Space, sid)
            if space is None or space.floor_id != obj.floor_id:
                raise ValueError(f"{key} 快照引用的空间不在该楼层")
        door_values = {
            "floor_id": obj.floor_id,
            "space_a_id": fields.get("space_a_id"),
            "space_b_id": fields.get("space_b_id"),
            "is_entrance": bool(fields.get("is_entrance") or False),
            "opening_status": fields.get("opening_status") or OpeningStatus.UNKNOWN.value,
        }
        if row is None:
            db.add(Door(object_id=obj.id, **door_values))
        else:
            for key, value in door_values.items():
                setattr(row, key, value)
