"""建筑/楼层/空间/门/同层连接/跨层连接器数据访问（接口 9.x、10.x）。"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.indoor import Building, Connection, Connector, Door, Floor, Space
from app.models.map import MapObject


class BuildingRepository:
    @staticmethod
    def get(db: Session, building_id: uuid.UUID) -> Building | None:
        return db.get(Building, building_id)

    @staticmethod
    def add(db: Session, building: Building) -> Building:
        db.add(building)
        return building


class FloorRepository:
    @staticmethod
    def get(
        db: Session, floor_id: uuid.UUID, *, include_deleted: bool = False
    ) -> Floor | None:
        stmt = select(Floor).where(Floor.id == floor_id)
        if not include_deleted:
            stmt = stmt.where(Floor.deleted_at.is_(None))
        return db.scalar(stmt)

    @staticmethod
    def get_by_level(
        db: Session, building_id: uuid.UUID, level_index: int
    ) -> Floor | None:
        return db.scalar(
            select(Floor).where(
                Floor.building_id == building_id,
                Floor.level_index == level_index,
                Floor.deleted_at.is_(None),
            )
        )

    @staticmethod
    def list_for_building(db: Session, building_id: uuid.UUID) -> list[Floor]:
        rows = db.scalars(
            select(Floor)
            .where(Floor.building_id == building_id, Floor.deleted_at.is_(None))
            .order_by(Floor.level_index, Floor.id)
        ).all()
        return list(rows)

    @staticmethod
    def level_index_exists(
        db: Session,
        building_id: uuid.UUID,
        level_index: int,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> bool:
        stmt = (
            select(func.count())
            .select_from(Floor)
            .where(
                Floor.building_id == building_id,
                Floor.level_index == level_index,
                Floor.deleted_at.is_(None),
            )
        )
        if exclude_id is not None:
            stmt = stmt.where(Floor.id != exclude_id)
        return bool(db.scalar(stmt))

    @staticmethod
    def next_tombstone_level_index(db: Session, building_id: uuid.UUID) -> int:
        """已删除楼层的序号移入墓碑区间（<= -1000），以释放原序号给重建楼层。"""
        min_index = db.scalar(
            select(func.min(Floor.level_index)).where(
                Floor.building_id == building_id, Floor.deleted_at.is_not(None)
            )
        )
        if min_index is None:
            return -1000
        return min(-1000, int(min_index) - 1)

    @staticmethod
    def add(db: Session, floor: Floor) -> Floor:
        db.add(floor)
        return floor

    @staticmethod
    def count_objects(db: Session, floor_id: uuid.UUID) -> int:
        value = db.scalar(
            select(func.count())
            .select_from(MapObject)
            .where(MapObject.floor_id == floor_id, MapObject.deleted_at.is_(None))
        )
        return int(value or 0)

    @staticmethod
    def count_for_building(db: Session, building_id: uuid.UUID) -> int:
        value = db.scalar(
            select(func.count())
            .select_from(Floor)
            .where(Floor.building_id == building_id, Floor.deleted_at.is_(None))
        )
        return int(value or 0)


class SpaceRepository:
    @staticmethod
    def get(db: Session, space_id: uuid.UUID) -> Space | None:
        return db.get(Space, space_id)

    @staticmethod
    def get_alive(db: Session, space_id: uuid.UUID) -> Space | None:
        """空间存在且其 map_object 未被软删。"""
        return db.scalar(
            select(Space)
            .join(MapObject, MapObject.id == Space.object_id)
            .where(Space.object_id == space_id, MapObject.deleted_at.is_(None))
        )


class DoorRepository:
    @staticmethod
    def get(db: Session, door_id: uuid.UUID) -> Door | None:
        return db.get(Door, door_id)


class ConnectionRepository:
    @staticmethod
    def get(db: Session, connection_id: uuid.UUID) -> Connection | None:
        return db.get(Connection, connection_id)

    @staticmethod
    def list_for_floor(db: Session, floor_id: uuid.UUID) -> list[Connection]:
        rows = db.scalars(
            select(Connection)
            .where(Connection.floor_id == floor_id)
            .order_by(Connection.id)
        ).all()
        return list(rows)

    @staticmethod
    def exists_between(
        db: Session, floor_id: uuid.UUID, space_a_id: uuid.UUID, space_b_id: uuid.UUID
    ) -> bool:
        pair = {space_a_id, space_b_id}
        rows = db.scalars(
            select(Connection).where(Connection.floor_id == floor_id)
        ).all()
        return any({row.space_a_id, row.space_b_id} == pair for row in rows)

    @staticmethod
    def count_for_floor(db: Session, floor_id: uuid.UUID) -> int:
        value = db.scalar(
            select(func.count())
            .select_from(Connection)
            .where(Connection.floor_id == floor_id)
        )
        return int(value or 0)

    @staticmethod
    def add(db: Session, connection: Connection) -> Connection:
        db.add(connection)
        return connection


class ConnectorRepository:
    @staticmethod
    def get(db: Session, connector_id: uuid.UUID) -> Connector | None:
        return db.get(Connector, connector_id)

    @staticmethod
    def list_for_building(db: Session, building_id: uuid.UUID) -> list[Connector]:
        rows = db.scalars(
            select(Connector).where(Connector.building_id == building_id)
        ).all()
        return list(rows)

    @staticmethod
    def referencing_level(
        db: Session, building_id: uuid.UUID, level_index: int
    ) -> list[Connector]:
        rows = db.scalars(
            select(Connector)
            .join(MapObject, MapObject.id == Connector.object_id)
            .where(
                Connector.building_id == building_id,
                MapObject.deleted_at.is_(None),
            )
        ).all()
        return [row for row in rows if level_index in list(row.floor_ids or [])]

    @staticmethod
    def add(db: Session, connector: Connector) -> Connector:
        db.add(connector)
        return connector
