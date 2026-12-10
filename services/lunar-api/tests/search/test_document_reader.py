"""Attachment answers depend only on the injected immutable text interface."""

import asyncio


import json

import pytest

from lunar_api.common.documents import DocumentBlock, DocumentContent
from lunar_api.common.errors import ServiceError
from lunar_api.search.services.attachment_context import answer_from_attachment


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@pytest.mark.anyio
async def test_attachment_answers_use_the_reader_snapshot_and_validate_its_evidence():
    class Reader:
        async def read(self, conversation_id, identifier):
            assert (conversation_id, identifier) == ("chat", "file")
            return DocumentContent(
                "file",
                "minutes.html",
                7,
                (DocumentBlock("paragraph-17", "76 records.", False),),
            )

    response = {"content": "There were 76 records.", "blockIds": ["paragraph-17"]}

    async def complete(messages):
        payload = json.loads(messages[-1]["content"])
        assert payload["document"] == "[paragraph-17] 76 records."
        assert payload["filename"] == "minutes.html"
        return json.dumps(response)

    attachment = {"id": "file", "filename": "minutes.html"}
    text, evidence = await answer_from_attachment(
        Reader(),
        "chat",
        attachment,
        "How many records?",
        [],
        {},
        complete,
    )
    assert text == response["content"]
    assert evidence == {**attachment, "revision": 7, "blockIds": ["paragraph-17"]}

    response["blockIds"] = ["not-in-this-document"]
    with pytest.raises(ServiceError) as invalid:
        await answer_from_attachment(
            Reader(),
            "chat",
            attachment,
            "How many records?",
            [],
            {},
            complete,
        )
    assert invalid.value.status == 502
