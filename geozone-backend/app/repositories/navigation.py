"""导航与路线数据访问：导航图数据装载、手绘路线、导航历史（接口 12.x）。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.indoor import Connection, Connector, Door, Floor, Space
from app.models.map import MapObject, MapProject, NavigationHistory, Road, Route


@dataclass
class IndoorRows:
    floors: list[Floor]
    spaces: list[tuple[Space, MapObject]]
    doors: list[tuple[Door, MapObject]]
    connections: list[Connection]
    connectors: list[tuple[Connector, MapObject]]


class NavigationRepository:
    @staticmethod
    def load_indoor(db: Session, building_ids: list[uuid.UUID]) -> IndoorRows:
        """装载若干建筑的有效室内数据（未删除且连接器/同层连接开放）。"""
        if not building_ids:
            return IndoorRows(floors=[], spaces=[], doors=[], connections=[], connectors=[])
        floors = list(
            db.scalars(
                select(Floor)
                .where(Floor.building_id.in_(building_ids), Floor.deleted_at.is_(None))
                .order_by(Floor.level_index, Floor.id)
            ).all()
        )
        floor_ids = [floor.id for floor in floors]
        if not floor_ids:
            return IndoorRows(
                floors=floors, spaces=[], doors=[], connections=[], connectors=[]
            )
        space_rows = db.execute(
            select(Space, MapObject)
            .join(MapObject, MapObject.id == Space.object_id)
            .where(Space.floor_id.in_(floor_ids), MapObject.deleted_at.is_(None))
            .order_by(Space.object_id)
        ).all()
        door_rows = db.execute(
            select(Door, MapObject)
            .join(MapObject, MapObject.id == Door.object_id)
            .where(Door.floor_id.in_(floor_ids), MapObject.deleted_at.is_(None))
            .order_by(Door.object_id)
        ).all()
        connections = list(
            db.scalars(
                select(Connection)
                .where(Connection.floor_id.in_(floor_ids), Connection.is_open.is_(True))
                .order_by(Connection.id)
            ).all()
        )
        connector_rows = db.execute(
            select(Connector, MapObject)
            .join(MapObject, MapObject.id == Connector.object_id)
            .where(
                Connector.building_id.in_(building_ids),
                Connector.is_open.is_(True),
                MapObject.deleted_at.is_(None),
            )
            .order_by(Connector.object_id)
        ).all()
        return IndoorRows(
            floors=floors,
            spaces=[(row[0], row[1]) for row in space_rows],
            doors=[(row[0], row[1]) for row in door_rows],
            connections=connections,
            connectors=[(row[0], row[1]) for row in connector_rows],
        )

    @staticmethod
    def load_roads(
        db: Session,
        project_ids: list[uuid.UUID],
        visible_condition: Any,
    ) -> list[tuple[Road, MapObject]]:
        """装载可见且未删除的室外道路（结合对象可见条件在 SQL 层过滤）。"""
        if not project_ids:
            return []
        rows = db.execute(
            select(Road, MapObject)
            .join(MapObject, MapObject.id == Road.object_id)
            .join(MapProject, MapProject.id == MapObject.project_id)
            .where(
                MapObject.deleted_at.is_(None),
                MapProject.deleted_at.is_(None),
                MapObject.project_id.in_(project_ids),
                visible_condition,
            )
            .order_by(Road.object_id)
        ).all()
        return [(row[0], row[1]) for row in rows]


class RouteRepository:
    @staticmethod
    def get(
        db: Session, route_id: uuid.UUID, *, include_deleted: bool = False
    ) -> Route | None:
        stmt = select(Route).where(Route.id == route_id)
        if not include_deleted:
            stmt = stmt.where(Route.deleted_at.is_(None))
        return db.scalar(stmt)

    @staticmethod
    def list_for_project(db: Session, project_id: uuid.UUID) -> list[Route]:
        rows = db.scalars(
            select(Route)
            .where(Route.project_id == project_id, Route.deleted_at.is_(None))
            .order_by(Route.created_at.desc(), Route.id.desc())
        ).all()
        return list(rows)

    @staticmethod
    def add(db: Session, route: Route) -> Route:
        db.add(route)
        return route


class NavigationHistoryRepository:
    @staticmethod
    def add(db: Session, item: NavigationHistory) -> NavigationHistory:
        db.add(item)
        return item

    @staticmethod
    def get(db: Session, history_id: uuid.UUID) -> NavigationHistory | None:
        return db.get(NavigationHistory, history_id)

    @staticmethod
    def list_for_user(
        db: Session, user_id: uuid.UUID, *, page: int, page_size: int
    ) -> tuple[list[NavigationHistory], int]:
        conditions = [NavigationHistory.user_id == user_id]
        total = int(
            db.scalar(
                select(func.count()).select_from(NavigationHistory).where(*conditions)
            )
            or 0
        )
        rows = db.scalars(
            select(NavigationHistory)
            .where(*conditions)
            .order_by(NavigationHistory.created_at.desc(), NavigationHistory.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total
