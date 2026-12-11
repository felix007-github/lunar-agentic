from copy import deepcopy

from lunar_api.common.studio.errors import ServiceError


class MemoryChatStore:
    def __init__(self):
        self.messages, self.sequence = {}, 0
        self.fail = False
        self.on_save = None

    async def get(self, document, identity):
        return deepcopy(self.messages.get((document, identity)))

    async def list(self, document, before=None):
        items = [
            deepcopy(message)
            for (owner, _), message in self.messages.items()
            if owner == document and (before is None or message["sequence"] < before)
        ]
        return {"items": sorted(items, key=lambda item: item["sequence"]), "has_more": False}

    async def save(self, document, identity, message):
        if self.fail:
            raise ServiceError(503, "chat-storage-unavailable", "Storage unavailable")
        previous = self.messages.get((document, identity))
        self.sequence += previous is None
        result = {
            **deepcopy(message),
            "id": identity,
            "review_case_id": document,
            "sequence": previous["sequence"] if previous else self.sequence,
            "created_at": previous["created_at"] if previous else "2026-10-31T00:00:00Z",
        }
        self.messages[(document, identity)] = result
        if self.on_save:
            self.on_save(result)
        return deepcopy(result)


class StreamingModel:
    def __init__(self, output):
        self.output, self.requests = output, []

    async def complete(self, messages, on_delta=None):
        self.requests.append(messages)
        if on_delta:
            for index in range(0, len(self.output), 3):
                await on_delta(self.output[index : index + 3])
        return self.output
