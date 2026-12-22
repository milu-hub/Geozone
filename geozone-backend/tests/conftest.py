from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def app():
    from app.main import create_app

    return create_app()


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    # 不使用 with 上下文：单测不触发 lifespan（ensure_bucket 会尝试连对象存储）
    yield TestClient(app)
