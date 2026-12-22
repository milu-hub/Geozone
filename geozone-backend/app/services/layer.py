"""图层服务：图层 CRUD、乐观锁更新与项目内重排（接口 6.1~6.5）。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.core.exceptions import NotFound, ObjectVersionConflict, ValidationFailed
from app.models.enums import PermissionLevel
from app.models.map import MapLayer
from app.models.user import User
from app.repositories.layer import LayerRepository
from app.repositories.project import ProjectRepository
from app.schemas.layer import (
    LayerCreateRequest,
    LayerOrderRequest,
    LayerOut,
    LayerUpdateRequest,
)
from app.services.permission import PermissionService


def _layer_out(layer: MapLayer) -> LayerOut:
    return LayerOut(
        id=layer.id,
        project_id=layer.project_id,
        name=layer.name,
        order_index=layer.order_index,
        default_visible=layer.default_visible,
        style=dict(layer.style or {}),
        version=layer.version,
        created_at=layer.created_at,
        updated_at=layer.updated_at,
    )


def _load_project(db: Session, project_id: uuid.UUID):
    project = ProjectRepository.get(db, project_id)
    if project is None:
        raise NotFound("项目不存在")
    return project


class LayerService:
    @staticmethod
    def list_layers(db: Session, user: User, project_id: uuid.UUID) -> list[LayerOut]:
        project = _load_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.VIEW.value)
        return [_layer_out(layer) for layer in LayerRepository.list_for_project(db, project_id)]

    @staticmethod
    def create_layer(
        db: Session, user: User, project_id: uuid.UUID, payload: LayerCreateRequest
    ) -> LayerOut:
        project = _load_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        layer = MapLayer(
            project_id=project_id,
            name=payload.name,
            order_index=LayerRepository.next_order_index(db, project_id),
            default_visible=payload.default_visible,
            style=dict(payload.style or {}),
        )
        LayerRepository.add(db, layer)
        db.commit()
        return _layer_out(layer)

    @staticmethod
    def update_layer(
        db: Session, user: User, layer_id: uuid.UUID, payload: LayerUpdateRequest
    ) -> LayerOut:
        layer = LayerRepository.get(db, layer_id)
        if layer is None:
            raise NotFound("图层不存在")
        project = _load_project(db, layer.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        values: dict[str, object] = {}
        if payload.name is not None:
            values["name"] = payload.name
        if payload.default_visible is not None:
            values["default_visible"] = payload.default_visible
        if payload.style is not None:
            values["style"] = dict(payload.style)

        if not values:
            if layer.version != payload.expected_version:
                raise ObjectVersionConflict(
                    details={
                        "resource": "layer",
                        "id": str(layer.id),
                        "latest_version": layer.version,
                    }
                )
            return _layer_out(layer)

        result = db.execute(
            update(MapLayer)
            .where(
                MapLayer.id == layer.id,
                MapLayer.version == payload.expected_version,
                MapLayer.deleted_at.is_(None),
            )
            .values(**values, version=MapLayer.version + 1, updated_at=func.now())
        )
        if int(getattr(result, "rowcount", 0) or 0) == 0:
            db.rollback()
            latest = LayerRepository.get(db, layer_id)
            if latest is None:
                raise NotFound("图层不存在")
            raise ObjectVersionConflict(
                details={
                    "resource": "layer",
                    "id": str(latest.id),
                    "latest_version": latest.version,
                }
            )
        db.commit()
        fresh = LayerRepository.get(db, layer_id)
        if fresh is None:
            raise NotFound("图层不存在")
        return _layer_out(fresh)

    @staticmethod
    def reorder_layer(
        db: Session, user: User, layer_id: uuid.UUID, payload: LayerOrderRequest
    ) -> list[LayerOut]:
        """把指定图层移动到目标位置并做 0..n-1 连续重排（严格乐观锁）。

        - 锁项目全部图层行串行化并发重排；目标图层版本必须等于 expected_version。
        - 凡 order_index 实际发生变化的图层 version+1（含目标图层），
          之后基于旧版本的 PATCH / 重排都会返回 OBJECT_VERSION_CONFLICT。
        - 目标位置未变化时视为幂等空操作，不递增任何版本。
        """
        layer = LayerRepository.get(db, layer_id)
        if layer is None:
            raise NotFound("图层不存在")
        project = _load_project(db, layer.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        layers = LayerRepository.list_for_project(db, project.id, for_update=True)
        target = next((item for item in layers if item.id == layer_id), None)
        if target is None:
            db.rollback()
            raise NotFound("图层不存在")
        if target.version != payload.expected_version:
            latest_version = target.version
            db.rollback()
            raise ObjectVersionConflict(
                details={
                    "resource": "layer",
                    "id": str(layer_id),
                    "latest_version": latest_version,
                }
            )
        if payload.order_index >= len(layers):
            db.rollback()
            raise ValidationFailed("order_index 超出范围")

        current_index = layers.index(target)
        layers.pop(current_index)
        layers.insert(payload.order_index, target)

        now = datetime.now(UTC)
        for index, item in enumerate(layers):
            if item.order_index != index:
                item.order_index = index
                item.version += 1
                item.updated_at = now
        db.commit()
        return [_layer_out(item) for item in layers]

    @staticmethod
    def delete_layer(db: Session, user: User, layer_id: uuid.UUID) -> None:
        layer = LayerRepository.get(db, layer_id)
        if layer is None:
            raise NotFound("图层不存在")
        project = _load_project(db, layer.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        if LayerRepository.has_objects(db, layer.id):
            raise ValidationFailed("图层下存在对象，无法删除")
        layer.deleted_at = datetime.now(UTC)
        db.commit()
