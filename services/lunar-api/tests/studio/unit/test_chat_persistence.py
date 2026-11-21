import asyncio
import json
from pathlib import Path

import pytest

from lunar_api.studio.core.text import units
from lunar_api.studio.services.chat.history import bounded_exchange
from lunar_api.studio.services.chat.service import ChatService
from lunar_api.studio.services.chat.workflow import run_chat
from lunar_api.studio.services.gateway.provider import GatewayProvider
from tests.studio.fakes import MemoryChatStore, StreamingModel

BODY = json.loads((Path(__file__).parents[1] / "fixtures/edit-v1.json").read_text("utf-8"))[
    "createRequest"
]


@pytest.mark.parametrize("outcome", ["accepted", "rejected"])
def test_exact_edit_excerpt_survives_outcome_and_history_reload(outcome):
    async def scenario():
        store = MemoryChatStore()
        chat = ChatService(store)
        document = BODY["documentId"]
        await chat.begin(document, "turn-1", BODY["instruction"])
        provider = GatewayProvider(
            StreamingModel(
                json.dumps(
                    {
                        "kind": "replace_selection",
                        "replacementText": "Gamma",
                        "summary": "Change Beta",
                    }
                )
            )
        )
        result = await run_chat(BODY, "turn-1", chat, provider)
        await chat.report(
            document, "turn-1", {"outcome": outcome, "proposalId": result["proposal"]["proposalId"]}
        )
        await chat.begin(document, "turn-2", BODY["instruction"])
        prepared = await chat.prepare(BODY, "turn-2")
        exchange = prepared["conversation"]["exchanges"][0]
        assert exchange["edit"] == {"before": "Beta", "after": "Gamma"}
        assert exchange["outcome"] == outcome

    asyncio.run(scenario())


def test_edit_excerpts_share_utf16_history_budget():
    exchange = bounded_exchange(
        "i" * 10000, "r" * 20000, edit={"before": "😀" * 10000, "after": "😁" * 10000}
    )
    assert units(exchange["edit"]["before"]) == 2000
    assert units(exchange["edit"]["after"]) == 2000
    assert (
        sum(units(exchange[key]) for key in ("instruction", "response"))
        + sum(units(value) for value in exchange["edit"].values())
        <= 12000
    )


@pytest.mark.parametrize("proposal", [False, True])
def test_disconnect_between_history_writes_preserves_finished_reply(proposal):
    async def scenario():
        assistant_saved, allow_finish = asyncio.Event(), asyncio.Event()

        class PausingStore(MemoryChatStore):
            async def save(self, document, identity, message):
                saved = await super().save(document, identity, message)
                if identity == "turn-1-assistant":
                    assistant_saved.set()
                    await allow_finish.wait()
                return saved

        store = PausingStore()
        chat = ChatService(store)
        await chat.begin(BODY["documentId"], "turn-1", BODY["instruction"])
        output = (
            {"kind": "replace_selection", "replacementText": "Gamma", "summary": "Change Beta"}
            if proposal
            else {"kind": "message", "message": "Finished reply"}
        )
        provider = GatewayProvider(StreamingModel(json.dumps(output)))
        work = asyncio.create_task(run_chat(BODY, "turn-1", chat, provider))
        await asyncio.wait_for(assistant_saved.wait(), 3)
        work.cancel()
        allow_finish.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(work, 3)

        assistant = store.messages[(BODY["documentId"], "turn-1-assistant")]
        assert assistant["status"] == ("pending" if proposal else "complete")
        assert assistant["content"] == ("Change Beta" if proposal else "Finished reply")
        assert store.messages[(BODY["documentId"], "turn-1-user")]["status"] == "complete"

    asyncio.run(scenario())
