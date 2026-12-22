"""数据导入导出服务（接口 15.1~15.3、详细设计 4.6）。

导出（geojson）：FeatureCollection + 平台扩展段
  meta / features（WGS84 geometry + local_geometry/professional 等属性）
  object_types（所用类型及字段定义）、layers、floors?、connectors?、attachments（附件清单）
导出（gpx）：仅点与线（面/其他几何跳过），GPX 1.1。
导入（geojson）：读取上传的导出包，以新增方式写入目标项目——
  对象类型按 code 解析（平台类型 > 项目已有 > 按 object_types 定义创建）；
  图层按 name 复用或创建；建筑按旧 ID 重映射后建楼层；
  室内对象按 space→door→其他顺序重映射 floor/parent/space 引用；
  连接器按 connectors 扩展段经 ConnectorService 重建；区域仅当目标项目存在同 ID 时保留；
  逐条失败写入 errors 不中断整批；顶层格式/解析失败则任务失败。
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, cast
from xml.sax.saxutils import escape

from fastapi import BackgroundTasks
from geoalchemy2.elements import WKBElement, WKTElement
from geoalchemy2.shape import to_shape
from minio.error import S3Error
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    AppError,
    Forbidden,
    NotFound,
    ResourceUnavailable,
    ValidationFailed,
)
from app.core.storage import get_object_bytes
from app.models.attachment import Attachment
from app.models.base import new_uuid
from app.models.enums import (
    FieldType,
    GeometryKind,
    ObjectStatus,
    PermissionLevel,
    Visibility,
)
from app.models.indoor import Floor
from app.models.map import (
    AttributeDefinition,
    MapLayer,
    MapObject,
    MapProject,
    ObjectType,
)
from app.models.user import User
from app.repositories.attachment import AttachmentRepository
from app.repositories.importexport import ImportExportRepository
from app.repositories.layer import LayerRepository
from app.repositories.object import ObjectRepository
from app.repositories.object_type import (
    AttributeDefinitionRepository,
    ObjectTypeRepository,
)
from app.repositories.project import ProjectRepository
from app.repositories.region import RegionRepository
from app.schemas.importexport import ExportCreateRequest, ImportCreateRequest
from app.schemas.indoor import BuildingCreateRequest, ConnectorCreateRequest
from app.schemas.object import ObjectCreateRequest
from app.schemas.task import TaskAcceptedOut
from app.services import professional as prof
from app.services.cache_invalidation import invalidate_nav_cache
from app.services.indoor import BuildingService, ConnectorService
from app.services.object import ObjectService
from app.services.permission import PermissionService
from app.services.platform_types import PLATFORM_INDOOR_TYPES, ensure_platform_type
from app.services.task import build_task_state, write_task_state
from app.spatial.geometry import geom_to_geojson

logger = logging.getLogger("geozone.importexport")

_ALL_INCLUDE = ("objects", "floors", "connectors")
_GEOMETRY_KINDS = {m.value for m in GeometryKind}
_FIELD_TYPES = {m.value for m in FieldType}
_VISIBILITY_VALUES = {m.value for m in Visibility}
_STATUS_VALUES = {m.value for m in ObjectStatus}
_OPENING_STATUS_VALUES = {"unknown", "open", "restricted", "closed"}
_VERIFIED_VALUES = {"unverified", "field_verified", "platform_verified"}
_GEOJSON_CONTENT_TYPE = "application/geo+json"
_GPX_CONTENT_TYPE = "application/gpx+xml"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def normalize_include(include: list[str] | None) -> list[str]:
    """include 去重并规范顺序；省略/空视为全选三类。"""
    chosen = [item for item in _ALL_INCLUDE if item in (include or [])]
    return chosen if chosen else list(_ALL_INCLUDE)


def _uuid_or_none(value: object) -> uuid.UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        return None


def _iter_strings(value: object) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)


# ---------------------------------------------------------------------------
# 导出构建
# ---------------------------------------------------------------------------


def _export_type_definitions(
    db: Session, type_by_id: dict[uuid.UUID, ObjectType]
) -> list[dict[str, Any]]:
    attrs_by_type = AttributeDefinitionRepository.list_for_types(db, list(type_by_id))
    definitions: list[dict[str, Any]] = []
    for obj_type in sorted(type_by_id.values(), key=lambda item: item.code):
        attrs = attrs_by_type.get(obj_type.id, [])
        definitions.append(
            {
                "code": obj_type.code,
                "name": obj_type.name,
                "icon": obj_type.icon,
                "geometry_kind": obj_type.geometry_kind,
                "is_system": obj_type.is_system,
                "attributes": [
                    {
                        "key": attr.key,
                        "label": attr.label,
                        "field_type": attr.field_type,
                        "required": attr.required,
                        "default_value": attr.default_value,
                        "options": attr.options,
                        "searchable": attr.searchable,
                        "schema_version": attr.schema_version,
                    }
                    for attr in attrs
                ],
            }
        )
    return definitions


def _build_geojson_document(
    db: Session,
    project: MapProject,
    objects: list[MapObject],
    include: list[str],
    region_id: uuid.UUID | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    type_by_id = ImportExportRepository.object_types_by_ids(
        db, {obj.object_type_id for obj in objects}
    )
    prof_map = prof.serialize_many(db, objects)

    features: list[dict[str, Any]] = []
    for obj in objects:
        obj_type = type_by_id.get(obj.object_type_id)
        features.append(
            {
                "type": "Feature",
                "id": str(obj.id),
                "geometry": geom_to_geojson(obj.geom),
                "properties": {
                    "object_type": obj_type.code if obj_type is not None else None,
                    "name": obj.name,
                    "description": obj.description,
                    "layer_id": str(obj.layer_id) if obj.layer_id is not None else None,
                    "region_id": str(obj.region_id) if obj.region_id is not None else None,
                    "parent_id": str(obj.parent_id) if obj.parent_id is not None else None,
                    "floor_id": str(obj.floor_id) if obj.floor_id is not None else None,
                    "tags": list(obj.tags or []),
                    "style": dict(obj.style or {}),
                    "custom_attributes": dict(obj.custom_attributes or {}),
                    "visibility": obj.visibility,
                    "status": obj.status,
                    "version": obj.version,
                    "owner_id": str(obj.owner_id),
                    "created_at": _iso(obj.created_at),
                    "updated_at": _iso(obj.updated_at),
                    "local_geometry": (
                        geom_to_geojson(obj.local_geom)
                        if obj.floor_id is not None
                        else None
                    ),
                    "professional": prof_map.get(obj.id),
                },
            }
        )

    layers = [
        {
            "id": str(layer.id),
            "name": layer.name,
            "order_index": layer.order_index,
            "default_visible": layer.default_visible,
            "style": dict(layer.style or {}),
        }
        for layer in LayerRepository.list_for_project(db, project.id)
    ]

    building_ids = [
        obj.id
        for obj in objects
        if (obj_type := type_by_id.get(obj.object_type_id)) is not None
        and obj_type.code == "building"
    ]

    floors_data: list[dict[str, Any]] = []
    if "floors" in include:
        for floor in ImportExportRepository.list_floors_for_buildings(db, building_ids):
            floors_data.append(
                {
                    "id": str(floor.id),
                    "building_id": str(floor.building_id),
                    "name": floor.name,
                    "level_index": floor.level_index,
                    "plane_size": floor.plane_size,
                    "height_m": float(floor.height_m) if floor.height_m is not None else None,
                    "anchor": floor.anchor,
                    "base_attachment_id": (
                        str(floor.base_attachment_id)
                        if floor.base_attachment_id is not None
                        else None
                    ),
                    "version": floor.version,
                    "created_at": _iso(floor.created_at),
                    "updated_at": _iso(floor.updated_at),
                }
            )

    connectors_data: list[dict[str, Any]] = []
    if "connectors" in include:
        for connector, connector_obj in ImportExportRepository.list_connectors(
            db, building_ids, [obj.id for obj in objects]
        ):
            connectors_data.append(
                {
                    "object_id": str(connector.object_id),
                    "building_id": str(connector.building_id),
                    "name": connector_obj.name,
                    "connector_type": connector.connector_type,
                    "floor_ids": list(connector.floor_ids or []),
                    "positions": connector.positions,
                    "from_pos": connector.from_pos,
                    "to_pos": connector.to_pos,
                    "bidirectional": connector.bidirectional,
                    "is_open": connector.is_open,
                    "accessible": connector.accessible,
                    "access_restriction": connector.access_restriction,
                    "verified_status": connector.verified_status,
                }
            )

    candidate_ids: set[uuid.UUID] = set()
    for floor_item in floors_data:
        uid = _uuid_or_none(floor_item.get("base_attachment_id"))
        if uid is not None:
            candidate_ids.add(uid)
    for obj in objects:
        for text in _iter_strings(obj.custom_attributes):
            uid = _uuid_or_none(text)
            if uid is not None:
                candidate_ids.add(uid)

    attachments_data = [
        {
            "id": str(attachment.id),
            "kind": attachment.kind,
            "filename": attachment.filename,
            "mime": attachment.mime,
            "size_bytes": attachment.size_bytes,
            "width": attachment.width,
            "height": attachment.height,
            "checksum": attachment.checksum,
            "created_at": _iso(attachment.created_at),
        }
        for attachment in ImportExportRepository.attachments_by_ids(db, candidate_ids)
    ]

    counts = {
        "objects": len(features),
        "floors": len(floors_data),
        "connectors": len(connectors_data),
        "attachments": len(attachments_data),
    }
    document: dict[str, Any] = {
        "type": "FeatureCollection",
        "geozone_export": "1.0",
        "metadata": {
            "project_id": str(project.id),
            "project_name": project.name,
            "exported_at": datetime.now(UTC).isoformat(),
            "format": "geojson",
            "include": include,
            "region_id": str(region_id) if region_id is not None else None,
            "counts": counts,
        },
        "features": features,
        "object_types": _export_type_definitions(db, type_by_id),
        "layers": layers,
        "attachments": attachments_data,
    }
    if "floors" in include:
        document["floors"] = floors_data
    if "connectors" in include:
        document["connectors"] = connectors_data
    return document, counts


def _build_gpx_document(
    db: Session, project: MapProject, objects: list[MapObject]
) -> tuple[bytes, dict[str, Any]]:
    """GPX 1.1 导出：仅点要素（wpt）与线要素（trk）；面与其他几何跳过。"""
    type_by_id = ImportExportRepository.object_types_by_ids(
        db, {obj.object_type_id for obj in objects}
    )
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="GEOZONE" xmlns="http://www.topografix.com/GPX/1/1">',
        f"<metadata><name>{escape(project.name)}</name>"
        f"<time>{datetime.now(UTC).isoformat()}</time></metadata>",
    ]
    exported = 0
    for obj in objects:
        try:
            shape = to_shape(cast("WKBElement | WKTElement", obj.geom))
        except Exception:  # noqa: BLE001 - 损坏几何跳过
            continue
        if shape.is_empty:
            continue
        obj_type = type_by_id.get(obj.object_type_id)
        code = obj_type.code if obj_type is not None else ""
        name = escape(obj.name)
        desc = escape(obj.description) if obj.description else ""
        if shape.geom_type == "Point":
            desc_tag = f"<desc>{desc}</desc>" if desc else ""
            parts.append(
                f'<wpt lat="{shape.y:.8f}" lon="{shape.x:.8f}">'
                f"<name>{name}</name>{desc_tag}<type>{escape(code)}</type></wpt>"
            )
            exported += 1
        elif shape.geom_type in ("LineString", "MultiLineString"):
            lines = [shape] if shape.geom_type == "LineString" else list(shape.geoms)
            track = [f"<trk><name>{name}</name>"]
            if desc:
                track.append(f"<desc>{desc}</desc>")
            track.append(f"<type>{escape(code)}</type>")
            for line in lines:
                track.append("<trkseg>")
                for x, y in line.coords:
                    track.append(f'<trkpt lat="{y:.8f}" lon="{x:.8f}"/>')
                track.append("</trkseg>")
            track.append("</trk>")
            parts.append("".join(track))
            exported += 1
    parts.append("</gpx>")
    return ("\n".join(parts) + "\n").encode("utf-8"), {"objects": exported}


def produce_export(
    db: Session,
    project: MapProject,
    fmt: str,
    include: list[str],
    region_id: uuid.UUID | None,
) -> tuple[bytes, str, str, dict[str, Any]]:
    """生成导出产物字节；返回 (data, 扩展名, content_type, 计数摘要)。"""
    objects = ImportExportRepository.list_export_objects(db, project.id, region_id)
    if fmt == "gpx":
        data, summary = _build_gpx_document(db, project, objects)
        return data, "gpx", _GPX_CONTENT_TYPE, summary
    document, counts = _build_geojson_document(db, project, objects, include, region_id)
    data = json.dumps(document, ensure_ascii=False).encode("utf-8")
    return data, "geojson", _GEOJSON_CONTENT_TYPE, counts


# ---------------------------------------------------------------------------
# 15.1 发起导出
# ---------------------------------------------------------------------------


class ExportService:
    @staticmethod
    def start_export(
        db: Session,
        user: User,
        project_id: uuid.UUID,
        payload: ExportCreateRequest,
        background_tasks: BackgroundTasks,
    ) -> TaskAcceptedOut:
        project = ProjectRepository.get(db, project_id)
        if project is None:
            raise NotFound("项目不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        if payload.region_id is not None:
            region = RegionRepository.get_in_project(db, project_id, payload.region_id)
            if region is None:
                raise NotFound("区域不存在")
        include = normalize_include(list(payload.include))
        task_id = str(new_uuid())
        state = build_task_state(
            task_id,
            kind="export",
            user_id=user.id,
            project_id=project_id,
            extra={
                "format": payload.format,
                "include": include,
                "region_id": str(payload.region_id) if payload.region_id is not None else None,
            },
        )
        if not write_task_state(task_id, state):
            raise ResourceUnavailable("任务状态存储暂不可用")

        from app.tasks.importexport import run_export_task

        background_tasks.add_task(
            run_export_task,
            task_id,
            str(user.id),
            str(project_id),
            payload.format,
            include,
            str(payload.region_id) if payload.region_id is not None else None,
        )
        return TaskAcceptedOut(task_id=task_id)


# ---------------------------------------------------------------------------
# 15.2 发起导入
# ---------------------------------------------------------------------------


class ImportService:
    @staticmethod
    def start_import(
        db: Session,
        user: User,
        project_id: uuid.UUID,
        payload: ImportCreateRequest,
        background_tasks: BackgroundTasks,
    ) -> TaskAcceptedOut:
        project = ProjectRepository.get(db, project_id)
        if project is None:
            raise NotFound("项目不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        attachment = AttachmentRepository.get(db, payload.attachment_id)
        if attachment is None:
            raise NotFound("附件不存在")
        if attachment.owner_id != user.id:
            raise Forbidden("仅附件上传者可导入该文件")
        task_id = str(new_uuid())
        state = build_task_state(
            task_id,
            kind="import",
            user_id=user.id,
            project_id=project_id,
            extra={"attachment_id": str(payload.attachment_id)},
        )
        if not write_task_state(task_id, state):
            raise ResourceUnavailable("任务状态存储暂不可用")

        from app.tasks.importexport import run_import_task

        background_tasks.add_task(
            run_import_task,
            task_id,
            str(user.id),
            str(project_id),
            str(payload.attachment_id),
        )
        return TaskAcceptedOut(task_id=task_id)


# ---------------------------------------------------------------------------
# 15.2 导入执行
# ---------------------------------------------------------------------------


def _error_text(exc: Exception) -> str:
    if isinstance(exc, AppError):
        return exc.message
    if isinstance(exc, ValidationError):
        return "数据校验失败"
    return "处理失败"


def load_attachment_bytes(attachment: Attachment) -> bytes:
    try:
        return get_object_bytes(attachment.file_key)
    except S3Error as exc:
        raise ValidationFailed("导入文件不存在或无法读取") from exc
    except Exception as exc:  # noqa: BLE001 - 对象存储故障统一按任务失败处理
        raise ValidationFailed("读取导入文件失败") from exc


def _parse_import_payload(raw: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValidationFailed("导入文件不是合法 JSON") from exc
    if (
        not isinstance(payload, dict)
        or payload.get("type") != "FeatureCollection"
        or not isinstance(payload.get("features"), list)
    ):
        raise ValidationFailed("导入文件不是有效的 GeoJSON 导出包")
    return payload


def _create_type_from_definition(
    db: Session, project: MapProject, definition: dict[str, Any]
) -> ObjectType:
    code = str(definition.get("code") or "").strip()
    geometry_kind = str(definition.get("geometry_kind") or "")
    if not code or geometry_kind not in _GEOMETRY_KINDS:
        raise ValidationFailed("导入对象类型定义不合法")
    name = str(definition.get("name") or code).strip()[:64] or code[:64]
    icon = definition.get("icon")
    obj_type = ObjectType(
        project_id=project.id,
        code=code[:32],
        name=name,
        icon=str(icon)[:64] if isinstance(icon, str) and icon else None,
        geometry_kind=geometry_kind,
        is_system=False,
    )
    db.add(obj_type)
    db.flush()
    attrs = definition.get("attributes")
    if isinstance(attrs, list):
        for raw_attr in attrs:
            if not isinstance(raw_attr, dict):
                raise ValidationFailed("导入字段定义不合法")
            key = str(raw_attr.get("key") or "").strip()
            field_type = str(raw_attr.get("field_type") or "")
            if not key or field_type not in _FIELD_TYPES:
                raise ValidationFailed("导入字段定义不合法")
            label = str(raw_attr.get("label") or key).strip()[:64] or key[:64]
            schema_version = raw_attr.get("schema_version", 1)
            db.add(
                AttributeDefinition(
                    object_type_id=obj_type.id,
                    key=key[:32],
                    label=label,
                    field_type=field_type,
                    required=bool(raw_attr.get("required", False)),
                    default_value=raw_attr.get("default_value"),
                    options=raw_attr.get("options"),
                    searchable=bool(raw_attr.get("searchable", False)),
                    schema_version=(
                        int(schema_version) if isinstance(schema_version, int) else 1
                    ),
                )
            )
    db.flush()
    return obj_type


def _resolve_types(
    db: Session,
    project: MapProject,
    features: list[Any],
    definitions: list[Any],
    connector_section_present: bool,
) -> tuple[dict[str, uuid.UUID], int]:
    """解析/补齐导入所需对象类型：平台类型 > 项目已有 > 平台已有 > 按导出定义创建。"""
    project_types = {t.code: t for t in ObjectTypeRepository.list_for_project(db, project.id)}
    platform_types = {t.code: t for t in ObjectTypeRepository.list_platform(db)}
    defs_by_code: dict[str, dict[str, Any]] = {}
    for definition in definitions:
        if isinstance(definition, dict) and isinstance(definition.get("code"), str):
            defs_by_code[definition["code"]] = definition

    needed: list[str] = []
    for feature in features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties")
        code = props.get("object_type") if isinstance(props, dict) else None
        if isinstance(code, str) and code and code not in needed:
            needed.append(code)
    if connector_section_present and "connector" not in needed:
        needed.append("connector")

    type_map: dict[str, uuid.UUID] = {}
    created = 0
    for code in needed:
        if code in PLATFORM_INDOOR_TYPES:
            type_map[code] = ensure_platform_type(db, code).id
            continue
        existing = project_types.get(code) or platform_types.get(code)
        if existing is not None:
            type_map[code] = existing.id
            continue
        definition = defs_by_code.get(code)
        if definition is None:
            continue
        type_map[code] = _create_type_from_definition(db, project, definition).id
        created += 1
    db.commit()
    return type_map, created


def _resolve_layers(
    db: Session, project: MapProject, layer_defs: list[Any]
) -> tuple[dict[str, uuid.UUID], int]:
    layer_map: dict[str, uuid.UUID] = {}
    existing = {layer.name: layer for layer in LayerRepository.list_for_project(db, project.id)}
    created = 0
    for raw_layer in layer_defs:
        if not isinstance(raw_layer, dict):
            continue
        name = str(raw_layer.get("name") or "").strip()[:64]
        if not name:
            continue
        layer = existing.get(name)
        if layer is None:
            raw_order = raw_layer.get("order_index")
            order_index = (
                int(raw_order)
                if isinstance(raw_order, int) and not isinstance(raw_order, bool)
                else LayerRepository.next_order_index(db, project.id)
            )
            style = raw_layer.get("style") if isinstance(raw_layer.get("style"), dict) else {}
            layer = MapLayer(
                project_id=project.id,
                name=name,
                order_index=max(0, order_index),
                default_visible=bool(raw_layer.get("default_visible", True)),
                style=style,
            )
            LayerRepository.add(db, layer)
            db.flush()
            existing[name] = layer
            created += 1
        old_id = raw_layer.get("id")
        if isinstance(old_id, str) and old_id:
            layer_map[old_id] = layer.id
    db.commit()
    return layer_map, created


def _resolve_object_ref(
    db: Session, project_id: uuid.UUID, id_map: dict[str, uuid.UUID], raw: object
) -> uuid.UUID | None:
    if not isinstance(raw, str) or not raw:
        return None
    if raw in id_map:
        return id_map[raw]
    uid = _uuid_or_none(raw)
    if uid is None:
        return None
    existing = ObjectRepository.get(db, uid)
    if existing is not None and existing.project_id == project_id:
        return uid
    return None


def _resolve_layer_ref(
    db: Session, project_id: uuid.UUID, layer_map: dict[str, uuid.UUID], raw: object
) -> uuid.UUID | None:
    if not isinstance(raw, str) or not raw:
        return None
    if raw in layer_map:
        return layer_map[raw]
    uid = _uuid_or_none(raw)
    if uid is None:
        return None
    if LayerRepository.get_in_project(db, project_id, uid) is not None:
        return uid
    return None


def _resolve_region_ref(
    db: Session, project_id: uuid.UUID, raw: object
) -> uuid.UUID | None:
    uid = _uuid_or_none(raw)
    if uid is None:
        return None
    if RegionRepository.get_in_project(db, project_id, uid) is not None:
        return uid
    return None


def _build_import_professional(
    code: str, raw_professional: object, id_map: dict[str, uuid.UUID]
) -> dict[str, Any] | None:
    if not isinstance(raw_professional, dict):
        return None
    if code == "space":
        section = raw_professional.get("space")
        if not isinstance(section, dict):
            return None
        space_type = section.get("space_type")
        if not isinstance(space_type, str) or not space_type:
            raise ValidationFailed("space 专业属性缺少 space_type")
        return {"space": {"space_type": space_type[:16]}}
    if code == "door":
        section = raw_professional.get("door")
        section = section if isinstance(section, dict) else {}

        def mapped_space(value: object) -> uuid.UUID | None:
            return id_map.get(value) if isinstance(value, str) else None

        opening = section.get("opening_status")
        if opening not in _OPENING_STATUS_VALUES:
            opening = "unknown"
        return {
            "door": {
                "space_a_id": mapped_space(section.get("space_a_id")),
                "space_b_id": mapped_space(section.get("space_b_id")),
                "is_entrance": bool(section.get("is_entrance", False)),
                "opening_status": opening,
            }
        }
    if code == "road":
        section = raw_professional.get("road")
        return {"road": section} if isinstance(section, dict) else None
    if code == "building":
        section = raw_professional.get("building")
        return {"building": section} if isinstance(section, dict) else None
    return None


def _build_import_request(
    db: Session,
    project: MapProject,
    feature: dict[str, Any],
    *,
    type_map: dict[str, uuid.UUID],
    id_map: dict[str, uuid.UUID],
    layer_map: dict[str, uuid.UUID],
    floor_map: dict[str, uuid.UUID],
) -> ObjectCreateRequest:
    props = feature["properties"]
    code = props.get("object_type")
    if not isinstance(code, str) or code not in type_map:
        raise ValidationFailed(f"对象类型未解析: {code}")
    name = str(props.get("name") or "").strip()
    if not name:
        raise ValidationFailed("对象缺少 name")

    old_floor = props.get("floor_id")
    floor_id: uuid.UUID | None = None
    local_geometry: dict[str, Any] | None = None
    geometry: dict[str, Any] | None = None
    if old_floor:
        if not isinstance(old_floor, str) or old_floor not in floor_map:
            raise ValidationFailed("对象所属楼层未导入或不存在")
        floor_id = floor_map[old_floor]
        raw_local = props.get("local_geometry")
        if not isinstance(raw_local, dict):
            raise ValidationFailed("室内对象缺少 local_geometry")
        local_geometry = raw_local
    else:
        raw_geometry = feature.get("geometry")
        if isinstance(raw_geometry, dict):
            geometry = raw_geometry
        elif code != "building":
            raise ValidationFailed("对象缺少 geometry")

    parent_id = _resolve_object_ref(db, project.id, id_map, props.get("parent_id"))
    layer_id = _resolve_layer_ref(db, project.id, layer_map, props.get("layer_id"))
    region_id = _resolve_region_ref(db, project.id, props.get("region_id"))
    visibility = props.get("visibility")
    if visibility not in _VISIBILITY_VALUES:
        visibility = "private"
    status = props.get("status")
    if status not in _STATUS_VALUES:
        status = "draft"
    raw_tags = props.get("tags")
    tags = (
        [str(tag) for tag in raw_tags if isinstance(tag, (str, int, float, bool))][:50]
        if isinstance(raw_tags, list)
        else []
    )
    style = props.get("style") if isinstance(props.get("style"), dict) else {}
    custom_attributes = (
        props.get("custom_attributes")
        if isinstance(props.get("custom_attributes"), dict)
        else {}
    )
    description = props.get("description")
    professional = _build_import_professional(code, props.get("professional"), id_map)
    return ObjectCreateRequest(
        object_type_id=type_map[code],
        name=name[:128],
        description=str(description)[:4000] if description is not None else None,
        geometry=geometry if floor_id is None else None,
        local_geometry=local_geometry,
        floor_id=floor_id,
        layer_id=layer_id,
        region_id=region_id,
        parent_id=parent_id,
        tags=tags,
        style=style,
        custom_attributes=custom_attributes,
        visibility=visibility,
        status=status,
        professional=professional,
    )


def _create_imported_object(
    db: Session,
    user: User,
    project: MapProject,
    feature: dict[str, Any],
    *,
    type_map: dict[str, uuid.UUID],
    id_map: dict[str, uuid.UUID],
    layer_map: dict[str, uuid.UUID],
    floor_map: dict[str, uuid.UUID],
) -> uuid.UUID:
    request = _build_import_request(
        db,
        project,
        feature,
        type_map=type_map,
        id_map=id_map,
        layer_map=layer_map,
        floor_map=floor_map,
    )
    props = feature["properties"]
    code = props.get("object_type")
    if code == "building" and request.geometry is None and request.local_geometry is None:
        # 9.1 允许无轮廓建筑（空几何占位）：沿用建筑创建服务
        section: dict[str, Any] = {}
        if isinstance(request.professional, dict) and isinstance(
            request.professional.get("building"), dict
        ):
            section = request.professional["building"]
        building_type = section.get("building_type")
        address = section.get("address")
        building_payload = BuildingCreateRequest(
            name=request.name,
            description=request.description,
            visibility=request.visibility,
            geometry=None,
            building_type=str(building_type)[:32] if building_type else None,
            address=str(address)[:255] if address else None,
        )
        building_out = BuildingService.create_building(
            db, user, project.id, building_payload
        )
        return building_out.id
    out = ObjectService.create_object(db, user, project.id, request)
    return out.id


def _order_by_parent(pairs: list[tuple[int, dict[str, Any]]]) -> list[tuple[int, dict[str, Any]]]:
    by_id: dict[str, tuple[int, dict[str, Any]]] = {}
    for index, feature in pairs:
        feature_id = feature.get("id")
        if isinstance(feature_id, str) and feature_id:
            by_id[feature_id] = (index, feature)
    ordered: list[tuple[int, dict[str, Any]]] = []
    visit_state: dict[str, int] = {}

    def visit(index: int, feature: dict[str, Any]) -> None:
        feature_id = feature.get("id")
        key = feature_id if isinstance(feature_id, str) and feature_id else ""
        if key and visit_state.get(key) == 2:
            return
        if key and visit_state.get(key) == 1:
            return
        if key:
            visit_state[key] = 1
        props = feature.get("properties") or {}
        parent = props.get("parent_id")
        if isinstance(parent, str) and parent in by_id and visit_state.get(parent) != 2:
            parent_index, parent_feature = by_id[parent]
            visit(parent_index, parent_feature)
        if key:
            visit_state[key] = 2
        ordered.append((index, feature))

    for index, feature in pairs:
        visit(index, feature)
    return ordered


def _parse_raw_floor(raw_floor: dict[str, Any]) -> tuple[str, int, Any, dict | None, float | None]:
    name = str(raw_floor.get("name") or "").strip()
    level = raw_floor.get("level_index")
    anchor = raw_floor.get("anchor")
    if not name or isinstance(level, bool) or not isinstance(level, int):
        raise ValidationFailed("楼层缺少 name/level_index")
    if not isinstance(anchor, (dict, list)):
        raise ValidationFailed("楼层缺少 anchor")
    raw_plane = raw_floor.get("plane_size")
    plane = raw_plane if isinstance(raw_plane, dict) else None
    raw_height = raw_floor.get("height_m")
    height = (
        float(raw_height)
        if isinstance(raw_height, (int, float)) and not isinstance(raw_height, bool)
        else None
    )
    return name[:32], level, anchor, plane, height


def apply_import(
    db: Session, user: User, project: MapProject, raw: bytes
) -> dict[str, Any]:
    payload = _parse_import_payload(raw)
    raw_features: list[Any] = cast(list[Any], payload["features"])
    raw_types = payload.get("object_types")
    definitions: list[Any] = raw_types if isinstance(raw_types, list) else []
    raw_layers = payload.get("layers")
    layer_defs: list[Any] = raw_layers if isinstance(raw_layers, list) else []
    connector_section = payload.get("connectors")
    connector_section_present = isinstance(connector_section, list)

    errors: list[dict[str, Any]] = []
    type_map, types_created = _resolve_types(
        db, project, raw_features, definitions, connector_section_present
    )
    layer_map, layers_created = _resolve_layers(db, project, layer_defs)

    id_map: dict[str, uuid.UUID] = {}
    floor_map: dict[str, uuid.UUID] = {}
    objects_created = 0
    floors_created = 0
    connectors_created = 0

    outdoor: list[tuple[int, dict[str, Any]]] = []
    indoor: list[tuple[int, dict[str, Any]]] = []
    for index, feature in enumerate(raw_features):
        if (
            not isinstance(feature, dict)
            or feature.get("type") != "Feature"
            or not isinstance(feature.get("properties"), dict)
        ):
            errors.append({"index": index, "error": "Feature 格式不合法"})
            continue
        props = feature["properties"]
        if props.get("object_type") == "connector":
            if not connector_section_present:
                errors.append(
                    {
                        "index": index,
                        "id": feature.get("id"),
                        "name": props.get("name"),
                        "error": "连接器缺少 connectors 扩展数据",
                    }
                )
            continue
        if props.get("floor_id"):
            indoor.append((index, feature))
        else:
            outdoor.append((index, feature))

    # 1) 室外对象（建筑、入口、道路、POI 等），按 parent_id 拓扑排序
    for index, feature in _order_by_parent(outdoor):
        props = feature["properties"]
        old_id = str(feature.get("id") or "")
        try:
            new_id = _create_imported_object(
                db,
                user,
                project,
                feature,
                type_map=type_map,
                id_map=id_map,
                layer_map=layer_map,
                floor_map=floor_map,
            )
        except Exception as exc:  # noqa: BLE001 - 单条失败记录并继续
            db.rollback()
            logger.warning("导入对象失败 index=%s: %s", index, exc)
            errors.append(
                {
                    "index": index,
                    "id": feature.get("id"),
                    "name": props.get("name"),
                    "error": _error_text(exc),
                }
            )
            continue
        if old_id:
            id_map[old_id] = new_id
        objects_created += 1

    # 2) 楼层（依赖已导入建筑）
    raw_floors = payload.get("floors")
    if isinstance(raw_floors, list):
        for raw_floor in raw_floors:
            if not isinstance(raw_floor, dict):
                errors.append({"kind": "floor", "error": "楼层数据不合法"})
                continue
            old_floor_id = str(raw_floor.get("id") or "")
            old_building_id = str(raw_floor.get("building_id") or "")
            new_building_id = id_map.get(old_building_id)
            if new_building_id is None:
                errors.append(
                    {
                        "kind": "floor",
                        "id": old_floor_id,
                        "error": "所属建筑未导入",
                    }
                )
                continue
            try:
                name, level, anchor, plane, height = _parse_raw_floor(raw_floor)
                building_obj = ObjectRepository.get(db, new_building_id)
                if building_obj is None or building_obj.project_id != project.id:
                    raise ValidationFailed("所属建筑不存在")
                floor = Floor(
                    id=new_uuid(),
                    building_id=new_building_id,
                    name=name,
                    level_index=level,
                    plane_size=plane,
                    height_m=height,
                    anchor=anchor,
                    base_attachment_id=None,
                    version=1,
                )
                db.add(floor)
                db.commit()
                invalidate_nav_cache(new_building_id)
            except Exception as exc:  # noqa: BLE001 - 单条楼层失败继续
                db.rollback()
                logger.warning("导入楼层失败 id=%s: %s", old_floor_id, exc)
                errors.append(
                    {"kind": "floor", "id": old_floor_id, "error": _error_text(exc)}
                )
                continue
            if old_floor_id:
                floor_map[old_floor_id] = floor.id
            floors_created += 1

    # 3) 室内对象：space 先于 door 以建立空间引用映射
    space_pairs = [
        (i, f) for i, f in indoor if f["properties"].get("object_type") == "space"
    ]
    door_pairs = [(i, f) for i, f in indoor if f["properties"].get("object_type") == "door"]
    other_pairs = [
        (i, f)
        for i, f in indoor
        if f["properties"].get("object_type") not in ("space", "door")
    ]
    ordered_indoor = [
        *_order_by_parent(space_pairs),
        *_order_by_parent(door_pairs),
        *_order_by_parent(other_pairs),
    ]
    for index, feature in ordered_indoor:
        props = feature["properties"]
        old_id = str(feature.get("id") or "")
        try:
            new_id = _create_imported_object(
                db,
                user,
                project,
                feature,
                type_map=type_map,
                id_map=id_map,
                layer_map=layer_map,
                floor_map=floor_map,
            )
        except Exception as exc:  # noqa: BLE001 - 单条失败记录并继续
            db.rollback()
            logger.warning("导入室内对象失败 index=%s: %s", index, exc)
            errors.append(
                {
                    "index": index,
                    "id": feature.get("id"),
                    "name": props.get("name"),
                    "error": _error_text(exc),
                }
            )
            continue
        if old_id:
            id_map[old_id] = new_id
        objects_created += 1

    # 4) 连接器（依赖已导入建筑与楼层）
    if connector_section_present and isinstance(connector_section, list):
        for raw_connector in connector_section:
            if not isinstance(raw_connector, dict):
                errors.append({"kind": "connector", "error": "连接器数据不合法"})
                continue
            old_object_id = str(raw_connector.get("object_id") or "")
            try:
                new_building_id = id_map.get(str(raw_connector.get("building_id") or ""))
                if new_building_id is None:
                    raise ValidationFailed("连接器所属建筑未导入")
                floor_ids = raw_connector.get("floor_ids")
                positions = raw_connector.get("positions")
                if not isinstance(floor_ids, list) or not isinstance(positions, list):
                    raise ValidationFailed("连接器缺少 floor_ids/positions")
                raw_name = raw_connector.get("name")
                raw_restriction = raw_connector.get("access_restriction")
                verified = raw_connector.get("verified_status")
                connector_type = raw_connector.get("connector_type")
                if connector_type not in ("stairs", "elevator", "escalator", "ramp"):
                    raise ValidationFailed("连接器类型不合法")
                request = ConnectorCreateRequest(
                    name=str(raw_name)[:128] if raw_name else None,
                    connector_type=cast(Any, connector_type),
                    floor_ids=floor_ids,
                    positions=positions,
                    bidirectional=bool(raw_connector.get("bidirectional", True)),
                    is_open=bool(raw_connector.get("is_open", True)),
                    accessible=bool(raw_connector.get("accessible", False)),
                    access_restriction=(
                        str(raw_restriction)[:64] if raw_restriction else None
                    ),
                    verified_status=(
                        verified if verified in _VERIFIED_VALUES else "unverified"
                    ),
                )
                connector_out = ConnectorService.create_connector(
                    db, user, new_building_id, request
                )
            except Exception as exc:  # noqa: BLE001 - 单条连接器失败继续
                db.rollback()
                logger.warning("导入连接器失败 id=%s: %s", old_object_id, exc)
                errors.append(
                    {
                        "kind": "connector",
                        "id": old_object_id,
                        "error": _error_text(exc),
                    }
                )
                continue
            if old_object_id:
                id_map[old_object_id] = connector_out.id
            connectors_created += 1

    return {
        "objects": objects_created,
        "floors": floors_created,
        "connectors": connectors_created,
        "object_types_created": types_created,
        "layers_created": layers_created,
        "errors": errors[:100],
        "errors_count": len(errors),
    }
