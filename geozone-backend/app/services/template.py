"""模板：从项目提取 payload、应用模板到新项目、模板列表/保存/删除（接口 4.2、7.5~7.7）。

payload 结构（apply_template 与 build_project_template_payload 共用）：
{
  "object_types": [
    { "code", "name", "icon"?, "geometry_kind", "is_system"?,
      "attributes": [ { "key", "label", "field_type", "required"?, "default_value"?,
                        "options"?, "searchable"?, "schema_version"? } ] }
  ],
  "layers": [
    { "name", "order_index"?, "default_visible"?, "style"? }
  ]
}
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.core.exceptions import Forbidden, NotFound, ValidationFailed
from app.models.enums import FieldType, GeometryKind, PermissionLevel, WorkspaceRole
from app.models.map import AttributeDefinition, MapLayer, MapProject, MapTemplate, ObjectType
from app.models.user import User
from app.repositories.layer import LayerRepository
from app.repositories.object_type import (
    AttributeDefinitionRepository,
    ObjectTypeRepository,
)
from app.repositories.project import ProjectRepository
from app.repositories.template import TemplateRepository
from app.repositories.workspace import WorkspaceRepository
from app.schemas.template import TemplateCreateRequest, TemplateOut
from app.services.permission import PermissionService

_GEOMETRY_KINDS = {m.value for m in GeometryKind}
_FIELD_TYPES = {m.value for m in FieldType}


def _as_dict(value: object) -> dict | None:
    return value if isinstance(value, dict) else None


def apply_template(db: Session, project: MapProject, payload: object) -> None:
    """将模板内容复制进项目（在调用方事务内执行，不提交）。"""
    data = _as_dict(payload)
    if data is None:
        raise ValidationFailed("模板内容不合法")

    object_types = data.get("object_types") or []
    layers = data.get("layers") or []
    if not isinstance(object_types, list) or not isinstance(layers, list):
        raise ValidationFailed("模板内容不合法")

    seen_codes: set[str] = set()
    for raw_type in object_types:
        item = _as_dict(raw_type)
        if item is None:
            raise ValidationFailed("模板对象类型不合法")
        code = str(item.get("code") or "").strip()
        name = str(item.get("name") or "").strip()
        geometry_kind = str(item.get("geometry_kind") or "")
        if not code or not name or geometry_kind not in _GEOMETRY_KINDS:
            raise ValidationFailed("模板对象类型不合法")
        if code in seen_codes:
            raise ValidationFailed(f"模板包含重复的对象类型: {code}")
        seen_codes.add(code)

        object_type = ObjectType(
            project_id=project.id,
            code=code[:32],
            name=name[:64],
            icon=item.get("icon"),
            geometry_kind=geometry_kind,
            is_system=bool(item.get("is_system", False)),
        )
        db.add(object_type)
        db.flush()

        raw_attrs = item.get("attributes") or []
        if not isinstance(raw_attrs, list):
            raise ValidationFailed("模板字段定义不合法")
        seen_keys: set[str] = set()
        for raw_attr in raw_attrs:
            attr = _as_dict(raw_attr)
            if attr is None:
                raise ValidationFailed("模板字段定义不合法")
            key = str(attr.get("key") or "").strip()
            label = str(attr.get("label") or "").strip()
            field_type = str(attr.get("field_type") or "")
            if not key or not label or field_type not in _FIELD_TYPES or key in seen_keys:
                raise ValidationFailed("模板字段定义不合法")
            seen_keys.add(key)
            db.add(
                AttributeDefinition(
                    object_type_id=object_type.id,
                    key=key[:32],
                    label=label[:64],
                    field_type=field_type,
                    required=bool(attr.get("required", False)),
                    default_value=attr.get("default_value"),
                    options=attr.get("options"),
                    searchable=bool(attr.get("searchable", False)),
                    schema_version=int(attr.get("schema_version", 1)),
                )
            )

    for raw_layer in layers:
        layer = _as_dict(raw_layer)
        if layer is None:
            raise ValidationFailed("模板图层不合法")
        layer_name = str(layer.get("name") or "").strip()
        if not layer_name:
            raise ValidationFailed("模板图层不合法")
        db.add(
            MapLayer(
                project_id=project.id,
                name=layer_name[:64],
                order_index=int(layer.get("order_index", 0)),
                default_visible=bool(layer.get("default_visible", True)),
                style=dict(_as_dict(layer.get("style")) or {}),
            )
        )


def build_project_template_payload(db: Session, project_id: uuid.UUID) -> dict:
    """从项目提取对象类型、字段定义、图层与样式快照（接口 7.6，结构同 apply_template）。"""
    object_types = ObjectTypeRepository.list_for_project(db, project_id)
    attrs_map = AttributeDefinitionRepository.list_for_types(db, [t.id for t in object_types])
    layers = LayerRepository.list_for_project(db, project_id)
    return {
        "object_types": [
            {
                "code": item.code,
                "name": item.name,
                "icon": item.icon,
                "geometry_kind": item.geometry_kind,
                "is_system": item.is_system,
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
                    for attr in attrs_map.get(item.id, [])
                ],
            }
            for item in object_types
        ],
        "layers": [
            {
                "name": layer.name,
                "order_index": layer.order_index,
                "default_visible": layer.default_visible,
                "style": dict(layer.style or {}),
            }
            for layer in layers
        ],
    }


def _template_out(template: MapTemplate) -> TemplateOut:
    return TemplateOut(
        id=template.id,
        name=template.name,
        workspace_id=template.workspace_id,
        source_project_id=template.source_project_id,
        created_at=template.created_at,
    )


class TemplateService:
    @staticmethod
    def list_templates(
        db: Session, user: User, workspace_id: uuid.UUID | None = None
    ) -> list[TemplateOut]:
        """平台模板 + 我的/团队模板；指定 workspace_id 时限定为该空间的模板。"""
        workspace_roles = PermissionService.user_workspace_roles(db, user.id)
        if workspace_id is not None:
            workspace = WorkspaceRepository.get(db, workspace_id)
            if workspace is None:
                raise NotFound("工作空间不存在")
            if workspace_id not in workspace_roles:
                raise Forbidden("无权访问该空间")
            workspace_ids = [workspace_id]
        else:
            workspace_ids = list(workspace_roles)
        rows = TemplateRepository.list_available(db, workspace_ids)
        return [_template_out(template) for template in rows]

    @staticmethod
    def create_template(
        db: Session, user: User, payload: TemplateCreateRequest
    ) -> TemplateOut:
        project = ProjectRepository.get(db, payload.source_project_id)
        if project is None:
            raise NotFound("项目不存在")
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)
        PermissionService.require_workspace(
            db, payload.workspace_id, user.id, PermissionLevel.EDIT.value
        )

        data = build_project_template_payload(db, project.id)
        template = MapTemplate(
            name=payload.name,
            workspace_id=payload.workspace_id,
            payload=data,
            source_project_id=project.id,
            created_by=user.id,
        )
        TemplateRepository.add(db, template)
        db.commit()
        return _template_out(template)

    @staticmethod
    def delete_template(db: Session, user: User, template_id: uuid.UUID) -> None:
        """模板属主或模板所属空间的 owner 可删除。"""
        template = TemplateRepository.get(db, template_id)
        if template is None:
            raise NotFound("模板不存在")
        allowed = template.created_by == user.id
        if not allowed and template.workspace_id is not None:
            workspace = WorkspaceRepository.get(db, template.workspace_id)
            if (
                workspace is not None
                and WorkspaceRepository.role_of(db, workspace, user.id)
                == WorkspaceRole.OWNER.value
            ):
                allowed = True
        if not allowed:
            raise Forbidden("无权限删除该模板")
        TemplateRepository.delete(db, template)
        db.commit()
