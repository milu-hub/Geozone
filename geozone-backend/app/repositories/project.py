"""项目与发布版本数据访问（接口 4.1~4.8）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.governance import MapVersion
from app.models.indoor import Building, Floor
from app.models.map import MapObject, MapProject, Region


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ProjectRepository:
    @staticmethod
    def get(db: Session, project_id: uuid.UUID, *, for_update: bool = False) -> MapProject | None:
        stmt = select(MapProject).where(
            MapProject.id == project_id,
            MapProject.deleted_at.is_(None),
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    @staticmethod
    def add(db: Session, project: MapProject) -> MapProject:
        db.add(project)
        return project

    @staticmethod
    def list_accessible(
        db: Session,
        *,
        workspace_ids: list[uuid.UUID],
        acl_project_ids: list[uuid.UUID],
        q: str | None,
        mine_user_id: uuid.UUID | None,
        page: int,
        page_size: int,
    ) -> tuple[list[MapProject], int]:
        access = []
        if workspace_ids:
            access.append(MapProject.workspace_id.in_(workspace_ids))
        if acl_project_ids:
            access.append(MapProject.id.in_(acl_project_ids))
        if not access:
            return [], 0

        conditions = [MapProject.deleted_at.is_(None), or_(*access)]
        if q:
            conditions.append(MapProject.name.ilike(f"%{_escape_like(q)}%", escape="\\"))
        if mine_user_id is not None:
            conditions.append(MapProject.created_by == mine_user_id)

        total = int(db.scalar(select(func.count()).select_from(MapProject).where(*conditions)) or 0)
        rows = db.scalars(
            select(MapProject)
            .where(*conditions)
            .order_by(MapProject.updated_at.desc(), MapProject.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    @staticmethod
    def accessible_ids(
        db: Session,
        user_id: uuid.UUID,
        workspace_ids: list[uuid.UUID],
        acl_project_ids: list[uuid.UUID],
    ) -> list[uuid.UUID]:
        """用户可访问的项目 ID 集合（创建者 / 所属空间 / 显式 ACL 授权）。"""
        access = [MapProject.created_by == user_id]
        if workspace_ids:
            access.append(MapProject.workspace_id.in_(workspace_ids))
        if acl_project_ids:
            access.append(MapProject.id.in_(acl_project_ids))
        rows = db.scalars(
            select(MapProject.id).where(
                MapProject.deleted_at.is_(None),
                or_(*access),
            )
        ).all()
        return list(rows)

    @staticmethod
    def count_objects_by_project(
        db: Session, project_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, int]:
        if not project_ids:
            return {}
        rows = db.execute(
            select(MapObject.project_id, func.count())
            .where(MapObject.project_id.in_(project_ids), MapObject.deleted_at.is_(None))
            .group_by(MapObject.project_id)
        ).all()
        return {project_id: int(count) for project_id, count in rows}

    @staticmethod
    def object_count(db: Session, project_id: uuid.UUID) -> int:
        return int(
            db.scalar(
                select(func.count())
                .select_from(MapObject)
                .where(MapObject.project_id == project_id, MapObject.deleted_at.is_(None))
            )
            or 0
        )

    @staticmethod
    def region_count(db: Session, project_id: uuid.UUID) -> int:
        return int(
            db.scalar(
                select(func.count())
                .select_from(Region)
                .where(Region.project_id == project_id, Region.deleted_at.is_(None))
            )
            or 0
        )

    @staticmethod
    def floor_count(db: Session, project_id: uuid.UUID) -> int:
        """项目下楼层数：floors → buildings → map_objects(project)。"""
        return int(
            db.scalar(
                select(func.count())
                .select_from(Floor)
                .join(Building, Building.object_id == Floor.building_id)
                .join(MapObject, MapObject.id == Building.object_id)
                .where(
                    MapObject.project_id == project_id,
                    MapObject.deleted_at.is_(None),
                    Floor.deleted_at.is_(None),
                )
            )
            or 0
        )


class MapVersionRepository:
    @staticmethod
    def add(db: Session, version: MapVersion) -> MapVersion:
        db.add(version)
        return version

    @staticmethod
    def get_by_version(
        db: Session, project_id: uuid.UUID, version_no: int
    ) -> MapVersion | None:
        return db.scalar(
            select(MapVersion).where(
                MapVersion.project_id == project_id,
                MapVersion.version_no == version_no,
            )
        )

    @staticmethod
    def max_version_no(db: Session, project_id: uuid.UUID) -> int:
        value = db.scalar(
            select(func.max(MapVersion.version_no)).where(MapVersion.project_id == project_id)
        )
        return int(value or 0)

    @staticmethod
    def list_for_project(
        db: Session, project_id: uuid.UUID, *, page: int, page_size: int
    ) -> tuple[list[MapVersion], int]:
        total = int(
            db.scalar(
                select(func.count())
                .select_from(MapVersion)
                .where(MapVersion.project_id == project_id)
            )
            or 0
        )
        rows = db.scalars(
            select(MapVersion)
            .where(MapVersion.project_id == project_id)
            .order_by(MapVersion.version_no.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total
