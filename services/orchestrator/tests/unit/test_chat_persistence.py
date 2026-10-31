import asyncio
import json
from pathlib import Path

import pytest

from orchestrator.services.chat.service import ChatService
from orchestrator.services.chat.workflow import run_chat
from orchestrator.services.gateway.provider import GatewayProvider
from tests.fakes import MemoryChatStore, StreamingModel

BODY = json.loads((Path(__file__).parents[1] / "fixtures/edit-v1.json").read_text("utf-8"))[
    "createRequest"
]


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
