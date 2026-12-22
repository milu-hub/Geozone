"""对象类型与字段定义服务（接口 7.1~7.4，详细设计 3.3.2）。"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import Forbidden, NotFound, ValidationFailed
from app.models.enums import PermissionLevel
from app.models.map import AttributeDefinition, ObjectType
from app.models.user import User
from app.repositories.object_type import (
    AttributeDefinitionRepository,
    ObjectTypeRepository,
)
from app.repositories.project import ProjectRepository
from app.schemas.object_type import (
    AttributeOut,
    ObjectTypeCreateRequest,
    ObjectTypeOut,
    ObjectTypeUpdateRequest,
)
from app.services.permission import PermissionService
from app.services.platform_types import ensure_platform_types

_CODE_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,31}$")
_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_SEARCHABLE_TYPES = {"text", "enum_single", "enum_multi"}


def _attr_out(attr: AttributeDefinition) -> AttributeOut:
    return AttributeOut(
        id=attr.id,
        key=attr.key,
        label=attr.label,
        field_type=attr.field_type,
        required=attr.required,
        searchable=attr.searchable,
        schema_version=attr.schema_version,
        options=attr.options,
        default_value=attr.default_value,
    )


def _type_out(
    object_type: ObjectType, attributes: list[AttributeDefinition]
) -> ObjectTypeOut:
    return ObjectTypeOut(
        id=object_type.id,
        project_id=object_type.project_id,
        code=object_type.code,
        name=object_type.name,
        icon=object_type.icon,
        geometry_kind=object_type.geometry_kind,
        is_system=object_type.is_system,
        attributes=[_attr_out(attr) for attr in attributes],
    )


def _validate_key(key: str) -> None:
    if not _KEY_PATTERN.match(key):
        raise ValidationFailed("字段 key 需为小写字母开头，仅含小写字母、数字、下划线且长度 ≤32")


def _validate_searchable(field_type: str, searchable: bool) -> None:
    if searchable and field_type not in _SEARCHABLE_TYPES:
        raise ValidationFailed("仅 text / enum_single / enum_multi 类型字段可开启 searchable")


def _load_project(db: Session, project_id: uuid.UUID):
    project = ProjectRepository.get(db, project_id)
    if project is None:
        raise NotFound("项目不存在")
    return project


class ObjectTypeService:
    @staticmethod
    def list_project_types(
        db: Session, user: User, project_id: uuid.UUID
    ) -> list[ObjectTypeOut]:
        project = _load_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.VIEW.value)
        types = ObjectTypeRepository.list_for_project(db, project_id)
        attrs_map = AttributeDefinitionRepository.list_for_types(db, [t.id for t in types])
        return [_type_out(t, attrs_map.get(t.id, [])) for t in types]

    @staticmethod
    def list_platform_types(db: Session) -> list[ObjectTypeOut]:
        ensure_platform_types(db)
        types = ObjectTypeRepository.list_platform(db)
        attrs_map = AttributeDefinitionRepository.list_for_types(db, [t.id for t in types])
        return [_type_out(t, attrs_map.get(t.id, [])) for t in types]

    @staticmethod
    def create_type(
        db: Session, user: User, project_id: uuid.UUID, payload: ObjectTypeCreateRequest
    ) -> ObjectTypeOut:
        project = _load_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        code = payload.code.strip()
        if not _CODE_PATTERN.match(code):
            raise ValidationFailed(
                "对象类型 code 需为字母开头，仅含字母、数字、下划线且长度 ≤32"
            )

        existing = ObjectTypeRepository.get_by_code(
            db, project_id, code, include_deleted=True
        )
        if existing is not None and existing.deleted_at is None:
            raise ValidationFailed(f"对象类型 code 已存在: {code}")

        prepared: list[dict[str, object]] = []
        seen_keys: set[str] = set()
        for item in payload.attributes:
            key = item.key.strip()
            _validate_key(key)
            if key in seen_keys:
                raise ValidationFailed(f"字段 key 重复: {key}")
            _validate_searchable(item.field_type, item.searchable)
            seen_keys.add(key)
            prepared.append(
                {
                    "key": key,
                    "label": item.label,
                    "field_type": item.field_type,
                    "required": item.required,
                    "searchable": item.searchable,
                    "options": item.options,
                    "default_value": item.default_value,
                }
            )

        try:
            if existing is not None:
                # 复用已软删的同 code 记录，释放唯一约束占用（等同“删除后可重建”）
                object_type = existing
                object_type.deleted_at = None
                object_type.name = payload.name
                object_type.icon = payload.icon
                object_type.geometry_kind = payload.geometry_kind
                object_type.is_system = False
                AttributeDefinitionRepository.delete_for_type(db, object_type.id)
                db.flush()
            else:
                object_type = ObjectType(
                    project_id=project_id,
                    code=code,
                    name=payload.name,
                    icon=payload.icon,
                    geometry_kind=payload.geometry_kind,
                    is_system=False,
                )
                ObjectTypeRepository.add(db, object_type)
                db.flush()

            for entry in prepared:
                AttributeDefinitionRepository.add(
                    db,
                    AttributeDefinition(
                        object_type_id=object_type.id,
                        key=str(entry["key"]),
                        label=str(entry["label"]),
                        field_type=str(entry["field_type"]),
                        required=bool(entry["required"]),
                        default_value=entry["default_value"],
                        options=entry["options"],
                        searchable=bool(entry["searchable"]),
                        schema_version=1,
                    ),
                )
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ValidationFailed("对象类型或字段定义冲突（code/key 重复）") from exc

        attrs = AttributeDefinitionRepository.list_for_type(db, object_type.id)
        return _type_out(object_type, attrs)

    @staticmethod
    def update_type(
        db: Session, user: User, type_id: uuid.UUID, payload: ObjectTypeUpdateRequest
    ) -> ObjectTypeOut:
        object_type = ObjectTypeRepository.get(db, type_id)
        if object_type is None:
            raise NotFound("对象类型不存在")
        if object_type.project_id is None:
            raise Forbidden("平台预置类型不可修改")
        project = _load_project(db, object_type.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        if payload.name is not None:
            object_type.name = payload.name
        if "icon" in payload.model_fields_set:
            object_type.icon = payload.icon
        if payload.geometry_kind is not None:
            object_type.geometry_kind = payload.geometry_kind

        if payload.attributes:
            existing = AttributeDefinitionRepository.list_for_type(db, object_type.id)
            by_id = {attr.id: attr for attr in existing}
            used_keys = {attr.key for attr in existing}
            seen_patch_ids: set[uuid.UUID] = set()

            for patch in payload.attributes:
                provided = patch.model_fields_set
                if patch.id is not None:
                    if patch.id in seen_patch_ids:
                        raise ValidationFailed("同一字段在 attributes 中重复出现")
                    seen_patch_ids.add(patch.id)
                    attr = by_id.get(patch.id)
                    if attr is None:
                        raise NotFound("字段定义不存在")

                    structural = False
                    new_key = attr.key
                    if "key" in provided and patch.key is not None:
                        candidate_key = patch.key.strip()
                        if candidate_key != attr.key:
                            _validate_key(candidate_key)
                            if candidate_key in used_keys:
                                raise ValidationFailed(f"字段 key 已存在: {candidate_key}")
                            new_key = candidate_key
                            structural = True
                    if (
                        "field_type" in provided
                        and patch.field_type is not None
                        and patch.field_type != attr.field_type
                    ):
                        structural = True
                    if (
                        "required" in provided
                        and patch.required is not None
                        and patch.required != attr.required
                    ):
                        structural = True
                    if (
                        "searchable" in provided
                        and patch.searchable is not None
                        and patch.searchable != attr.searchable
                    ):
                        structural = True
                    if (
                        "default_value" in provided
                        and patch.default_value != attr.default_value
                    ):
                        structural = True

                    if structural:
                        if not payload.bump_schema_version:
                            raise ValidationFailed(
                                "修改 key/field_type/required 等结构字段需 bump_schema_version=true"
                            )
                        attr.schema_version += 1
                        if new_key != attr.key:
                            used_keys.discard(attr.key)
                            used_keys.add(new_key)
                            attr.key = new_key

                    if "label" in provided and patch.label is not None:
                        attr.label = patch.label
                    if "options" in provided:
                        attr.options = patch.options
                    if "field_type" in provided and patch.field_type is not None:
                        attr.field_type = patch.field_type
                    if "required" in provided and patch.required is not None:
                        attr.required = patch.required
                    if "searchable" in provided and patch.searchable is not None:
                        attr.searchable = patch.searchable
                    if "default_value" in provided:
                        attr.default_value = patch.default_value
                    _validate_searchable(attr.field_type, attr.searchable)
                else:
                    # 追加新字段
                    if patch.key is None or patch.label is None or patch.field_type is None:
                        raise ValidationFailed("新增字段必须提供 key、label、field_type")
                    key = patch.key.strip()
                    _validate_key(key)
                    if key in used_keys:
                        raise ValidationFailed(f"字段 key 已存在: {key}")
                    searchable = bool(patch.searchable) if patch.searchable is not None else False
                    _validate_searchable(patch.field_type, searchable)
                    used_keys.add(key)
                    AttributeDefinitionRepository.add(
                        db,
                        AttributeDefinition(
                            object_type_id=object_type.id,
                            key=key,
                            label=patch.label,
                            field_type=patch.field_type,
                            required=bool(patch.required)
                            if patch.required is not None
                            else False,
                            default_value=patch.default_value,
                            options=patch.options,
                            searchable=searchable,
                            schema_version=1,
                        ),
                    )

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ValidationFailed("字段 key 已存在") from exc

        attrs = AttributeDefinitionRepository.list_for_type(db, object_type.id)
        return _type_out(object_type, attrs)

    @staticmethod
    def delete_type(db: Session, user: User, type_id: uuid.UUID) -> None:
        object_type = ObjectTypeRepository.get(db, type_id)
        if object_type is None:
            raise NotFound("对象类型不存在")
        if object_type.project_id is None:
            raise Forbidden("平台预置类型不可删除")
        project = _load_project(db, object_type.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.MANAGE.value)

        if object_type.is_system:
            raise ValidationFailed("系统预置对象类型不可删除")
        if ObjectTypeRepository.has_objects(db, object_type.id):
            raise ValidationFailed("对象类型已被对象引用，无法删除")
        object_type.deleted_at = datetime.now(UTC)
        db.commit()
