from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lunar_api.documents.app import create_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    """A client backed by an isolated, throwaway data dir per test."""
    return TestClient(create_app(data_dir=str(tmp_path)))
