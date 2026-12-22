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
