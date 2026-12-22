"""区域服务：区域树 CRUD 与几何校验（接口 5.1~5.4）。"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.core.exceptions import (
    GeometryInvalid,
    NotFound,
    ObjectVersionConflict,
    ValidationFailed,
)
from app.models.enums import PermissionLevel
from app.models.map import Region
from app.models.user import User
from app.repositories.project import ProjectRepository
from app.repositories.region import RegionRepository
from app.schemas.region import RegionCreateRequest, RegionOut, RegionUpdateRequest
from app.services.permission import PermissionService
from app.spatial.geometry import geojson_to_wkt, geom_to_geojson

_REGION_GEOMETRY_TYPES = {"Polygon", "MultiPolygon"}


def _region_out(region: Region) -> RegionOut:
    return RegionOut(
        id=region.id,
        project_id=region.project_id,
        parent_id=region.parent_id,
        name=region.name,
        geometry=geom_to_geojson(region.geom) or {},
        version=region.version,
        created_at=region.created_at,
        updated_at=region.updated_at,
    )


def _load_project(db: Session, project_id: uuid.UUID):
    project = ProjectRepository.get(db, project_id)
    if project is None:
        raise NotFound("项目不存在")
    return project


class RegionService:
    @staticmethod
    def list_regions(db: Session, user: User, project_id: uuid.UUID) -> list[RegionOut]:
        project = _load_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.VIEW.value)
        return [_region_out(region) for region in RegionRepository.list_for_project(db, project_id)]

    @staticmethod
    def create_region(
        db: Session, user: User, project_id: uuid.UUID, payload: RegionCreateRequest
    ) -> RegionOut:
        project = _load_project(db, project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        if payload.parent_id is not None:
            parent = RegionRepository.get_in_project(db, project_id, payload.parent_id)
            if parent is None:
                raise NotFound("父区域不存在")

        geom = geojson_to_wkt(
            payload.geometry,
            allowed_types=_REGION_GEOMETRY_TYPES,
            force_multipolygon=True,
        )
        region = Region(
            project_id=project_id,
            parent_id=payload.parent_id,
            name=payload.name,
            geom=geom,
        )
        RegionRepository.add(db, region)
        db.commit()
        return _region_out(region)

    @staticmethod
    def update_region(
        db: Session, user: User, region_id: uuid.UUID, payload: RegionUpdateRequest
    ) -> RegionOut:
        region = RegionRepository.get(db, region_id)
        if region is None:
            raise NotFound("区域不存在")
        project = _load_project(db, region.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        values: dict[str, object] = {}
        if payload.name is not None:
            values["name"] = payload.name
        if "geometry" in payload.model_fields_set:
            if payload.geometry is None:
                raise GeometryInvalid("geometry 不能为空")
            values["geom"] = geojson_to_wkt(
                payload.geometry,
                allowed_types=_REGION_GEOMETRY_TYPES,
                force_multipolygon=True,
            )

        if not values:
            # 无变更字段时仍校验版本
            if region.version != payload.expected_version:
                raise ObjectVersionConflict(
                    details={
                        "resource": "region",
                        "id": str(region.id),
                        "latest_version": region.version,
                    }
                )
            return _region_out(region)

        result = db.execute(
            update(Region)
            .where(
                Region.id == region.id,
                Region.version == payload.expected_version,
                Region.deleted_at.is_(None),
            )
            .values(**values, version=Region.version + 1, updated_at=func.now())
        )
        if int(getattr(result, "rowcount", 0) or 0) == 0:
            db.rollback()
            latest = RegionRepository.get(db, region_id)
            if latest is None:
                raise NotFound("区域不存在")
            raise ObjectVersionConflict(
                details={
                    "resource": "region",
                    "id": str(latest.id),
                    "latest_version": latest.version,
                }
            )
        db.commit()
        fresh = RegionRepository.get(db, region_id)
        if fresh is None:
            raise NotFound("区域不存在")
        return _region_out(fresh)

    @staticmethod
    def delete_region(db: Session, user: User, region_id: uuid.UUID) -> None:
        region = RegionRepository.get(db, region_id)
        if region is None:
            raise NotFound("区域不存在")
        project = _load_project(db, region.project_id)
        PermissionService.require_project(db, project, user, PermissionLevel.EDIT.value)

        if RegionRepository.has_children(db, region.id):
            raise ValidationFailed("区域下存在子区域，无法删除")
        if RegionRepository.has_objects(db, region.id):
            raise ValidationFailed("区域下存在对象，无法删除")
        region.deleted_at = datetime.now(UTC)
        db.commit()
