import json
from pathlib import Path

import pytest

from orchestrator.schemas.retrieval import IndexRequest, SearchRequest


@pytest.fixture
def contract():
    return json.loads((Path(__file__).parent / "fixtures/retrieval-v1.json").read_text())


@pytest.fixture
def index_request(contract):
    return IndexRequest.model_validate(contract["indexRequest"])


@pytest.fixture
def search_request(contract):
    return SearchRequest.model_validate(contract["searchRequest"])
