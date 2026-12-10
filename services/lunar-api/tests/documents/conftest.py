from __future__ import annotations

from pathlib import Path

import pytest

from tests.database import TestClient
from tests.factories import documents_app as create_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    """A client backed by an isolated, throwaway data dir per test."""
    return TestClient(create_app(data_dir=str(tmp_path)))
