import json

import pytest

from lunar_api.common.execution_log import LOGGER_NAME
from lunar_api.repositories.search.execution_log import log_result


@pytest.mark.parametrize(
    ("retrieval", "trace", "expected"),
    [
        (
            {"mode": "lexical", "fallbackReason": "vector-index-deferred"},
            [],
            {"retrievalMode": "lexical", "fallbackReason": "vector-index-deferred"},
        ),
        (
            {
                "mode": "lexical",
                "fallbackReason": "pageindex_no_verified_answer",
                "vectorFallbackReason": "vector-index-pending",
            },
            [],
            {
                "retrievalMode": "lexical",
                "fallbackReason": "pageindex_no_verified_answer",
                "vectorFallbackReason": "vector-index-pending",
            },
        ),
        (
            {"mode": "hybrid", "fallbackReason": "private data in an unknown upstream error"},
            [],
            {"retrievalMode": "hybrid", "fallbackReason": "other"},
        ),
        (
            {
                "mode": "hybrid",
                "vectorCoverage": "partial",
                "vectorFallbackReason": "vector-index-pending",
            },
            [],
            {
                "retrievalMode": "hybrid",
                "vectorCoverage": "partial",
                "vectorFallbackReason": "vector-index-pending",
            },
        ),
        (
            None,
            [
                {
                    "kind": "library_qa",
                    "status": "success",
                    "output": {"retrieval": {"mode": "pageindex"}},
                }
            ],
            {"retrievalMode": "pageindex"},
        ),
        (
            None,
            [{"kind": "library_contract", "status": "success", "output": {"itemIds": []}}],
            {"retrievalMode": "contract-lookup"},
        ),
        (None, [{"kind": "library_qa", "status": "success", "output": {"retrieval": {}}}], {}),
        (None, [{"kind": "resolve_material", "status": "skipped", "output": {}}], {}),
    ],
)
def test_request_log_records_only_actual_mode_and_bounded_fallback_reasons(
    caplog, retrieval, trace, expected
):
    private = "private data in an unknown upstream error"
    with caplog.at_level("INFO", logger=LOGGER_NAME):
        log_result(
            {"id": "request", "text": private, "retrieval": retrieval, "trace": trace},
            conversation_id="conversation",
            status="completed",
        )
    finished = json.loads(caplog.records[-1].getMessage())
    assert finished["event"] == "request.finished"
    assert finished["requestId"] == "request"
    assert finished["conversationId"] == "conversation"
    assert {
        key: finished[key]
        for key in ("retrievalMode", "fallbackReason", "vectorFallbackReason", "vectorCoverage")
        if key in finished
    } == expected
    assert private not in caplog.text
