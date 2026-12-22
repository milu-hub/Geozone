from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import SoftDeleteMixin, UpdatedAtMixin, in_check, new_uuid
from app.models.enums import ConnectionType, ConnectorType, OpeningStatus, VerificationStatus


class Building(Base, UpdatedAtMixin):
    """buildings — 建筑（主体 = map_objects，乐观锁复用 map_objects.version）。"""

    __tablename__ = "buildings"

    object_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), primary_key=True
    )
    building_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)


class Floor(Base, UpdatedAtMixin, SoftDeleteMixin):
    """floors — 楼层（level_index 判相邻；anchor 为本地→WGS84 锚定变换）。"""

    __tablename__ = "floors"
    __table_args__ = (UniqueConstraint("building_id", "level_index", name="uq_floors_building_level"),)

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    building_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("buildings.object_id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    level_index: Mapped[int] = mapped_column(Integer, nullable=False)
    plane_size: Mapped[object | None] = mapped_column(JSONB, nullable=True)
    height_m: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    anchor: Mapped[object] = mapped_column(JSONB, nullable=False)
    base_attachment_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("attachments.id", ondelete="RESTRICT"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


class Space(Base):
    """spaces — 室内基础空间（仅承载参与导航的基础空间；自定义室内区域走自定义 object_type）。"""

    __tablename__ = "spaces"

    object_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), primary_key=True
    )
    floor_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("floors.id", ondelete="RESTRICT"), nullable=False
    )
    # 建议值 room/corridor/shop/public_area，非封闭枚举（不加 CHECK，详细设计 3.3.3）
    space_type: Mapped[str] = mapped_column(String(16), nullable=False)
    area_m2: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)


class Door(Base):
    """doors — 门/出入口（同层通行载体之一）。"""

    __tablename__ = "doors"
    __table_args__ = (in_check("opening_status", OpeningStatus, "ck_doors_opening_status"),)

    object_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), primary_key=True
    )
    floor_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("floors.id", ondelete="RESTRICT"), nullable=False
    )
    space_a_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("spaces.object_id", ondelete="RESTRICT"), nullable=True
    )
    space_b_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("spaces.object_id", ondelete="RESTRICT"), nullable=True
    )
    is_entrance: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    opening_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=OpeningStatus.UNKNOWN.value,
        server_default=OpeningStatus.UNKNOWN.value,
    )


class Connector(Base):
    """connectors — 跨楼层连接器（跨层通行唯一载体，详见概要设计 5.3）。"""

    __tablename__ = "connectors"
    __table_args__ = (
        in_check("connector_type", ConnectorType, "ck_connectors_connector_type"),
        in_check("verified_status", VerificationStatus, "ck_connectors_verified_status"),
    )

    object_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), primary_key=True
    )
    building_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("buildings.object_id", ondelete="RESTRICT"), nullable=False
    )
    connector_type: Mapped[str] = mapped_column(String(16), nullable=False)
    floor_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)
    # 每层落点 [{level_index, x, y}]（接口 10.5 positions）；from_pos/to_pos 为首/末落点镜像保留
    positions: Mapped[object | None] = mapped_column(JSONB, nullable=True)
    from_pos: Mapped[object] = mapped_column(JSONB, nullable=False)
    to_pos: Mapped[object] = mapped_column(JSONB, nullable=False)
    bidirectional: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    is_open: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    accessible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    access_restriction: Mapped[str | None] = mapped_column(String(64), nullable=True)
    verified_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=VerificationStatus.UNVERIFIED.value,
        server_default=VerificationStatus.UNVERIFIED.value,
    )


class Connection(Base):
    """connections — 同层空间连接（同层通行载体；两端必须同层）。"""

    __tablename__ = "connections"
    __table_args__ = (in_check("connection_type", ConnectionType, "ck_connections_connection_type"),)

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    floor_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("floors.id", ondelete="RESTRICT"), nullable=False
    )
    space_a_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("spaces.object_id", ondelete="RESTRICT"), nullable=False
    )
    space_b_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("spaces.object_id", ondelete="RESTRICT"), nullable=False
    )
    connection_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ConnectionType.WALKABLE.value,
        server_default=ConnectionType.WALKABLE.value,
    )
    is_open: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
