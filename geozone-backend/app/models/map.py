from __future__ import annotations

import uuid

from geoalchemy2 import Geometry
from sqlalchemy import (
    Boolean,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import CreatedAtMixin, SoftDeleteMixin, UpdatedAtMixin, in_check, new_uuid
from app.models.enums import (
    FieldType,
    GeometryKind,
    ObjectStatus,
    ProjectStatus,
    RoadDirection,
    TravelMode,
    VerificationStatus,
    Visibility,
)


class MapProject(Base, UpdatedAtMixin, SoftDeleteMixin):
    """map_projects — 地图项目。"""

    __tablename__ = "map_projects"
    __table_args__ = (
        in_check("status", ProjectStatus, "ck_map_projects_status"),
        Index("idx_projects_workspace", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=ProjectStatus.ACTIVE.value,
        server_default=ProjectStatus.ACTIVE.value,
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )


class Region(Base, UpdatedAtMixin, SoftDeleteMixin):
    """regions — 区域（室外；树形结构）。"""

    __tablename__ = "regions"
    __table_args__ = (
        Index("idx_regions_project", "project_id"),
        Index("idx_regions_geom_gist", "geom", postgresql_using="gist"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_projects.id", ondelete="RESTRICT"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("regions.id", ondelete="RESTRICT"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    geom: Mapped[object] = mapped_column(
        Geometry(geometry_type="MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


class MapLayer(Base, UpdatedAtMixin, SoftDeleteMixin):
    """map_layers — 图层。"""

    __tablename__ = "map_layers"
    __table_args__ = (Index("idx_layers_project", "project_id"),)

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_projects.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    default_visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    style: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


class ObjectType(Base, UpdatedAtMixin, SoftDeleteMixin):
    """object_types — 对象类型（project_id NULL = 平台预置模板）。"""

    __tablename__ = "object_types"
    __table_args__ = (
        UniqueConstraint("project_id", "code", name="uq_object_types_project_code"),
        in_check("geometry_kind", GeometryKind, "ck_object_types_geometry_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_projects.id", ondelete="RESTRICT"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    icon: Mapped[str | None] = mapped_column(String(64), nullable=True)
    geometry_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    is_system: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class AttributeDefinition(Base, UpdatedAtMixin):
    """attribute_definitions — 自定义字段定义。"""

    __tablename__ = "attribute_definitions"
    __table_args__ = (
        UniqueConstraint("object_type_id", "key", name="uq_attrdef_type_key"),
        in_check("field_type", FieldType, "ck_attrdef_field_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    object_type_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("object_types.id", ondelete="RESTRICT"), nullable=False
    )
    key: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    field_type: Mapped[str] = mapped_column(String(16), nullable=False)
    required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    default_value: Mapped[object | None] = mapped_column(JSONB, nullable=True)
    options: Mapped[object | None] = mapped_column(JSONB, nullable=True)
    searchable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


class MapObject(Base, UpdatedAtMixin, SoftDeleteMixin):
    """map_objects — 通用地图对象（核心表，详细设计 3.3.2）。"""

    __tablename__ = "map_objects"
    __table_args__ = (
        Index("idx_objects_project", "project_id", "updated_at"),
        Index("idx_objects_type", "object_type_id"),
        Index("idx_objects_floor", "floor_id"),
        Index("idx_objects_geom_gist", "geom", postgresql_using="gist"),
        Index("idx_objects_tags_gin", "tags", postgresql_using="gin"),
        Index(
            "idx_objects_custom_attrs_gin",
            "custom_attributes",
            postgresql_using="gin",
            postgresql_ops={"custom_attributes": "jsonb_path_ops"},
        ),
        Index(
            "idx_objects_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        in_check("visibility", Visibility, "ck_objects_visibility"),
        in_check("status", ObjectStatus, "ck_objects_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_projects.id", ondelete="RESTRICT"), nullable=False
    )
    object_type_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("object_types.id", ondelete="RESTRICT"), nullable=False
    )
    layer_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_layers.id", ondelete="RESTRICT"), nullable=True
    )
    region_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("regions.id", ondelete="RESTRICT"), nullable=True
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 室外几何（WGS84）；室内对象亦派生写入，便于 bbox 联合查询
    geom: Mapped[object] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=4326, spatial_index=False), nullable=False
    )
    # 室内几何（楼层本地米制坐标，SRID 0，编辑真值）；室外对象为 NULL
    local_geom: Mapped[object | None] = mapped_column(
        Geometry(geometry_type="GEOMETRY", srid=0, spatial_index=False), nullable=True
    )
    # 室内对象所属楼层；NULL=室外。use_alter 打破 map_objects→floors→buildings→map_objects 循环外键
    floor_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("floors.id", ondelete="RESTRICT", name="fk_objects_floor", use_alter=True),
        nullable=True,
    )
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(Text), nullable=True)
    style: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    custom_attributes: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    visibility: Mapped[str] = mapped_column(
        String(16), nullable=False, default=Visibility.PRIVATE.value, server_default=Visibility.PRIVATE.value
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=ObjectStatus.DRAFT.value, server_default=ObjectStatus.DRAFT.value
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default=text("1"))


class Road(Base):
    """roads — 道路专业属性（1:1 扩展 map_objects，乐观锁复用 map_objects.version）。"""

    __tablename__ = "roads"
    __table_args__ = (
        in_check("direction", RoadDirection, "ck_roads_direction"),
        in_check("verified_status", VerificationStatus, "ck_roads_verified_status"),
    )

    object_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_objects.id", ondelete="RESTRICT"), primary_key=True
    )
    road_class: Mapped[str] = mapped_column(String(16), nullable=False)
    surface: Mapped[str | None] = mapped_column(String(16), nullable=True)
    width_m: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    slope_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    access_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    vehicle_limit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    height_limit_m: Mapped[float | None] = mapped_column(Numeric(6, 2), nullable=True)
    weight_limit_t: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    direction: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=RoadDirection.TWO_WAY.value,
        server_default=RoadDirection.TWO_WAY.value,
    )
    node_refs: Mapped[object | None] = mapped_column(JSONB, nullable=True)
    data_source: Mapped[str] = mapped_column(
        String(32), nullable=False, default="user", server_default="user"
    )
    verified_status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=VerificationStatus.UNVERIFIED.value,
        server_default=VerificationStatus.UNVERIFIED.value,
    )


class Route(Base, UpdatedAtMixin, SoftDeleteMixin):
    """routes — 用户手绘路线（默认不可导航）。"""

    __tablename__ = "routes"
    __table_args__ = (
        Index("idx_routes_project", "project_id"),
        in_check("travel_mode", TravelMode, "ck_routes_travel_mode"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    project_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_projects.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    travel_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default=TravelMode.FOOT.value, server_default=TravelMode.FOOT.value
    )
    points: Mapped[object] = mapped_column(JSONB, nullable=False)
    is_navigable: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )


class MapTemplate(Base, CreatedAtMixin):
    """map_templates — 用户模板（workspace_id NULL = 平台模板）。"""

    __tablename__ = "map_templates"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[object] = mapped_column(JSONB, nullable=False)
    source_project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("map_projects.id", ondelete="RESTRICT"), nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )


class NavigationHistory(Base, CreatedAtMixin):
    """navigation_history — 导航历史（第一版保留历史与轨迹记录）。"""

    __tablename__ = "navigation_history"
    __table_args__ = (
        Index("idx_nav_history_user", "user_id"),
        Index("idx_nav_history_created", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    request: Mapped[object] = mapped_column(JSONB, nullable=False)
    result_summary: Mapped[object | None] = mapped_column(JSONB, nullable=True)
