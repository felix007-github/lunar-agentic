import asyncio
import hashlib
import json

import pytest

from lunar_ai.errors import AIServiceError
from lunar_ai.services.search.library_answers import answer_library_question

CHUNK_ID = "a" * 32
RTO = "The recovery time objective is two hours."
RPO = "The recovery point objective is twenty-four hours."
PASSAGE = f"{RTO} {RPO}"


def _hit(chunk_id, text):
    return {
        "chunkId": chunk_id,
        "itemId": chunk_id[:12],
        "title": "Recovery plan",
        "revision": "policy-v1",
        "blockIds": ["recovery"],
        "text": text,
    }


def _citation(quote):
    return {"chunkId": CHUNK_ID, "quote": quote}


def _answer(question, answer, *background):
    async def complete(_messages):
        return json.dumps(answer)

    retrieval = {
        "mode": "lexical",
        "indexId": "a" * 64,
        "namespace": "test",
        "hits": [_hit(CHUNK_ID, PASSAGE), *background],
    }
    return asyncio.run(answer_library_question(question, retrieval, complete))


@pytest.mark.parametrize("inline_only", [False, True])
def test_two_recovery_claims_keep_distinct_exact_quotes_from_one_chunk(inline_only):
    citations = [_citation(RTO), _citation(RTO)]
    if not inline_only:
        citations.append(_citation(RPO))
    result = _answer(
        "What are the recovery time and recovery point goals?",
        {
            "answer": f"恢复时间为两小时：『{RTO}』。恢复点为二十四小时：“{RPO}”",
            "citations": citations,
        },
    )
    expected_ids = [
        f"rag:{CHUNK_ID}",
        f"rag:{CHUNK_ID}:{hashlib.sha256(RPO.encode()).hexdigest()[:12]}",
    ]
    assert [source["id"] for source in result["sources"]] == expected_ids
    assert [source["locationQuote"] for source in result["sources"]] == [RTO, RPO]
    assert [point["citationIds"][0] for point in result["summary"]["points"]] == expected_ids
    assert all(source["blockId"] == "recovery" for source in result["sources"])


def test_no_answer_discards_background_citations():
    result = _answer(
        "What is the penalty for missing the recovery objective?",
        {
            "answer": f"“{RTO}” The penalty is not stated.",
            "support": "none",
            "citations": [_citation(RTO)],
        },
    )
    assert result["evaluation"]["abstained"]
    assert result["sources"] == result["summary"]["points"] == []
    assert RTO not in result["summary"]["conclusion"]


def test_partial_answer_keeps_its_direct_quote_without_importing_uncited_context():
    context = "The standard includes a separate procedure for recovery exercises."
    result = _answer(
        "What is the recovery time and the penalty for missing it?",
        {
            "answer": f"Recovery time: “{RTO}” No basis for a penalty amount. Context: “{context}”",
            "support": "partial",
            "citations": [_citation(RTO)],
        },
        _hit("b" * 32, context),
    )
    assert not result["evaluation"]["abstained"]
    assert [source["text"] for source in result["sources"]] == [RTO]


def test_more_than_one_citation_to_a_chunk_still_validates_each_quote():
    with pytest.raises(AIServiceError) as error:
        _answer(
            "What is the recovery time?",
            {"answer": "Two hours.", "citations": [_citation(RTO), _citation("Invented quote.")]},
        )
    assert error.value.code == "invalid-library-answer"


@pytest.mark.parametrize(
    ("answer", "citations"),
    [
        ("RTO 为 24 小时，RPO 为 2 小时。", [RTO, RPO]),
        ("RPO 为 24 小时。", [RTO]),
        ("恢复时间不得超过 30 分钟。", [RTO]),
    ],
)
def test_exact_quote_cannot_validate_an_unsupported_conclusion(answer, citations):
    with pytest.raises(AIServiceError, match="关键数值") as error:
        _answer(
            "恢复目标是什么？", {"answer": answer, "citations": list(map(_citation, citations))}
        )
    assert error.value.code == "invalid-library-answer"


@pytest.mark.parametrize("quote", ["证明材料：双方验收确认单", "证明材料：启动计划"])
def test_table_row_adds_all_its_cells_only_after_validating_the_excerpt(quote):
    chunk_id = "b" * 32
    row = "付款阶段：项目验收；占比：30%；金额：二十四万元；证明材料：双方验收确认单"

    async def complete(messages):
        payload = json.loads(messages[-1]["content"])
        assert payload["evidence"][-1]["text"] == row
        assert payload["evidence"][-1]["tableRow"] is True
        return json.dumps(
            {
                "answer": "项目验收占30%。",
                "citations": [
                    {"chunkId": chunk_id, "quote": quote},
                    {"chunkId": chunk_id, "quote": "金额：二十四万元"},
                ],
            }
        )

    result = {
        "mode": "pageindex",
        "indexId": "a" * 64,
        "namespace": "test",
        "hits": [{**_hit(chunk_id, row), "blockIds": ["row:b000048"], "tableRow": True}],
    }

    async def answer():
        return await answer_library_question("项目验收的付款比例和凭证是什么？", result, complete)

    if quote not in row:
        with pytest.raises(AIServiceError) as error:
            asyncio.run(answer())
        assert error.value.code == "invalid-library-answer"
    else:
        output = asyncio.run(answer())
        (source,) = output["sources"]
        assert source["text"] == source["locationQuote"] == row
        assert output["summary"]["points"] == [{"text": row, "citationIds": [f"rag:{chunk_id}"]}]
