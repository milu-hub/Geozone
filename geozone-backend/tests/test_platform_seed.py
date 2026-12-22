"""平台预置对象类型种子测试（接口 7.1 / 详细设计 4.1 室内模块）。"""

from __future__ import annotations

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.map import ObjectType
from app.services.platform_types import PLATFORM_INDOOR_TYPES

PRESET_CODES = set(PLATFORM_INDOOR_TYPES)


def test_platform_object_types_seeded_idempotently(accounts):
    account = accounts.register(prefix="ps")
    client = accounts.client
    headers = accounts.auth_headers(account)

    first = client.get("/api/v1/object-types/platform", headers=headers)
    assert first.status_code == 200, first.text
    codes = {item["code"] for item in first.json()}
    assert PRESET_CODES <= codes

    second = client.get("/api/v1/object-types/platform", headers=headers)
    assert second.status_code == 200
    assert second.json() == first.json(), "重复调用平台类型接口不应产生重复行"

    with SessionLocal() as db:
        rows = db.scalars(
            select(ObjectType).where(
                ObjectType.project_id.is_(None),
                ObjectType.code.in_(PRESET_CODES),
                ObjectType.deleted_at.is_(None),
            )
        ).all()
        by_code: dict[str, ObjectType] = {}
        for row in rows:
            assert row.code not in by_code, f"平台类型重复: {row.code}"
            by_code[row.code] = row
            assert row.is_system is True
        assert set(by_code) == PRESET_CODES
        assert {code: (row.name, row.geometry_kind) for code, row in by_code.items()} == {
            code: spec for code, spec in PLATFORM_INDOOR_TYPES.items()
        }
