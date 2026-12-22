from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from tests.support import AccountFactory, infra_ready


@pytest.fixture(scope="session")
def app():
    from app.main import create_app

    return create_app()


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    # 不使用 with 上下文：单测不触发 lifespan（ensure_bucket 会尝试连对象存储）
    yield TestClient(app)


@pytest.fixture(scope="session")
def _infra_ready() -> bool:
    return infra_ready()


@pytest.fixture()
def accounts(client: TestClient, _infra_ready: bool) -> Iterator[AccountFactory]:
    if not _infra_ready:
        pytest.skip("需要运行中的 PostgreSQL 与 Redis（docker compose up）")
    factory = AccountFactory(client)
    yield factory
    factory.cleanup()
