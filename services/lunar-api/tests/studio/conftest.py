import json
from pathlib import Path

import pytest

from lunar_api.studio.schemas.retrieval import IndexRequest, SearchRequest


@pytest.fixture(autouse=True)
def isolated_runtime_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "orchestrator-data"))
    monkeypatch.setenv("RSI_API_URL", "http://127.0.0.1:1")


@pytest.fixture
def contract():
    return json.loads((Path(__file__).parent / "fixtures/retrieval-v1.json").read_text())


@pytest.fixture
def index_request(contract):
    return IndexRequest.model_validate(contract["indexRequest"])


@pytest.fixture
def search_request(contract):
    return SearchRequest.model_validate(contract["searchRequest"])
