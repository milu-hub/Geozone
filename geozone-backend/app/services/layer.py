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
        """把指定图层移动到目标位置，并对项目内全部图层做 0..n-1 连续重排。"""
        layer = LayerRepository.get(db, layer_id)
        if layer is None:
            raise NotFound("图层不存在")
        project = _load_project(db, layer.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        layers = LayerRepository.list_for_project(db, project.id)
        if payload.order_index >= len(layers):
            raise ValidationFailed("order_index 超出范围")
        current_index = next(i for i, item in enumerate(layers) if item.id == layer.id)
        target = layers.pop(current_index)
        layers.insert(payload.order_index, target)

        now = datetime.now(UTC)
        for index, item in enumerate(layers):
            if item.order_index != index:
                item.order_index = index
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
