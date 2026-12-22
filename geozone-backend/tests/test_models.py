from __future__ import annotations

import uuid

from app.core.database import Base
from app.models import *  # noqa: F401,F403
from app.models import __all__ as _model_names
from app.models.base import new_uuid


def test_all_28_tables_registered():
    assert len(Base.metadata.tables) == 28
    assert len(_model_names) == 28


def test_core_table_columns():
    objects = Base.metadata.tables["map_objects"]
    expected = {
        "id",
        "project_id",
        "object_type_id",
        "layer_id",
        "region_id",
        "parent_id",
        "name",
        "description",
        "geom",
        "local_geom",
        "floor_id",
        "tags",
        "style",
        "custom_attributes",
        "owner_id",
        "visibility",
        "status",
        "version",
        "created_at",
        "updated_at",
        "deleted_at",
    }
    assert expected <= set(objects.columns.keys())


def test_new_uuid_is_v7():
    u = new_uuid()
    assert isinstance(u, uuid.UUID)
    assert u.version == 7


def test_check_constraints_present_for_varchar_enums():
    users = Base.metadata.tables["users"]
    names = {c.name for c in users.constraints}
    assert "ck_users_status" in names
    objects = Base.metadata.tables["map_objects"]
    names = {c.name for c in objects.constraints}
    assert {"ck_objects_visibility", "ck_objects_status"} <= names


def test_enum_varchar_columns_fit_longest_value():
    """枚举列宽必须容纳所有设计枚举值（回归：platform_verified 17 字符曾超 varchar(16)）。"""
    from app.models import enums

    enum_columns = [
        ("users", "status", enums.UserStatus),
        ("workspaces", "type", enums.WorkspaceType),
        ("workspace_members", "role", enums.WorkspaceRole),
        ("favorites", "target_type", enums.TargetType),
        ("map_projects", "status", enums.ProjectStatus),
        ("object_types", "geometry_kind", enums.GeometryKind),
        ("attribute_definitions", "field_type", enums.FieldType),
        ("map_objects", "visibility", enums.Visibility),
        ("map_objects", "status", enums.ObjectStatus),
        ("roads", "direction", enums.RoadDirection),
        ("roads", "verified_status", enums.VerificationStatus),
        ("routes", "travel_mode", enums.TravelMode),
        ("connectors", "connector_type", enums.ConnectorType),
        ("connectors", "verified_status", enums.VerificationStatus),
        ("doors", "opening_status", enums.OpeningStatus),
        ("connections", "connection_type", enums.ConnectionType),
        ("permissions", "resource_type", enums.ResourceType),
        ("permissions", "grantee_type", enums.GranteeType),
        ("permissions", "level", enums.PermissionLevel),
        ("map_versions", "source", enums.VersionSource),
        ("edit_logs", "action", enums.EditAction),
        ("contributions", "contribution_type", enums.ContributionType),
        ("contributions", "status", enums.ContributionStatus),
        ("reviews", "decision", enums.ReviewDecision),
        ("attachments", "kind", enums.AttachmentKind),
    ]
    for table_name, column_name, enum_cls in enum_columns:
        column = Base.metadata.tables[table_name].columns[column_name]
        longest = max(len(member.value) for member in enum_cls)
        assert column.type.length >= longest, (
            f"{table_name}.{column_name} varchar({column.type.length}) 无法容纳 {longest} 字符枚举值"
        )
