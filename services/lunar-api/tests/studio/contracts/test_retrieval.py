from copy import deepcopy

import pytest
from lunar_ai.runtime.studio.config import Settings
from lunar_ai.services.studio.retrieval import index_id
from pydantic import ValidationError

from lunar_api.schemas.studio.retrieval import IndexRequest, SearchRequest


def test_node_wire_fixture_and_index_identity(contract, index_request):
    assert index_request.model_dump(by_alias=True) == contract["indexRequest"]
    assert index_id(index_request) == contract["expectedIndexId"]


@pytest.mark.parametrize("value", [True, "7", -1, 1.5, 2**53])
def test_version_numbers_are_strict_js_safe_integers(contract, value):
    contract["indexRequest"]["baseVersion"]["revision"] = value
    with pytest.raises(ValidationError):
        IndexRequest.model_validate(contract["indexRequest"])


def test_rejects_extra_fields_duplicate_ids_and_snake_case(contract):
    original = contract["indexRequest"]
    for body in (
        {**original, "html": "untrusted"},
        {**original, "chunks": [original["chunks"][0], original["chunks"][0]]},
        {**original, "documentId": None},
    ):
        with pytest.raises(ValidationError):
            IndexRequest.model_validate(body)
    body = deepcopy(original)
    body["document_id"] = body.pop("documentId")
    with pytest.raises(ValidationError):
        IndexRequest.model_validate(body)


def test_utf16_limits_match_javascript(contract):
    body = contract["indexRequest"]
    body["documentId"] = "😀" * 128
    IndexRequest.model_validate(body)
    body["documentId"] += "😀"
    with pytest.raises(ValidationError, match="UTF-16"):
        IndexRequest.model_validate(body)


def test_search_defaults_and_limits(contract):
    body = contract["searchRequest"]
    del body["limit"]
    assert SearchRequest.model_validate(body).limit == 30
    for limit in (0, 101, True):
        with pytest.raises(ValidationError):
            SearchRequest.model_validate({**body, "limit": limit})


def test_configuration_isolated_defaults_and_secrets():
    settings = Settings(_env_file=None, retrieval_provider="none")
    assert settings.ai_provider == "none"
    assert settings.qdrant_collection == "lunar_orchestrator_chunks"
    with pytest.raises(ValidationError, match="ENDPOINT"):
        Settings(_env_file=None, retrieval_provider="qdrant")
    with pytest.raises(ValidationError, match="API_KEY"):
        Settings(
            _env_file=None, retrieval_provider="qdrant", ai_embedding_endpoint="http://test/v1"
        )
    first = Settings(_env_file=None, ai_embedding_api_key="private-key")
    second = Settings(_env_file=None, ai_embedding_api_key="another-key")
    assert "private-key" not in repr(first)
    assert first.embedding_namespace != second.embedding_namespace
    assert (
        first.embedding_namespace
        != first.model_copy(update={"ai_embedding_cache_version": "2"}).embedding_namespace
    )
