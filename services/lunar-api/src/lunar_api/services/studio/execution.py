"""Studio lifecycle tracking around the existing, real workflow."""

import asyncio

from lunar_api.common.studio.errors import ServiceError
from lunar_api.services.studio.chat_workflow import run_chat


class StudioExecution:
    def __init__(self, store):
        self.store = store

    async def execute(self, body, turn, chat, provider, emit=None, claimed_run=None):
        identifier, cached = self.store.reserve(body, turn, claimed_run)
        if cached is not None:
            return cached
        try:
            result = await run_chat(body, turn, chat, provider, emit)
        except asyncio.CancelledError:
            self.store.finish(
                body["requestId"],
                error=ServiceError(499, "request-cancelled", "执行已取消。"),
                cancelled=True,
            )
            raise
        except ServiceError as error:
            self.store.finish(body["requestId"], error=error)
            raise
        except Exception as error:
            failure = ServiceError(502, "provider-failed", "文档任务执行失败。")
            self.store.finish(body["requestId"], error=failure)
            raise failure from error
        self.store.finish(body["requestId"], result=result)
        return result

    def decorate(self, document, value, turn=None):
        # Keep durable run identifiers in history for execution-log lookups.
        result = {**value, "items": []}
        latest = None
        for message in value["items"]:
            metadata = dict(message.get("metadata_json", {}))
            identity = metadata.get("turnId", turn)
            if identity:
                run_id = self.store.run_id(document, identity)
                try:
                    self.store.get(run_id)
                except ServiceError as error:
                    if error.status != 404:
                        raise
                else:
                    metadata["runId"] = latest = run_id
            result["items"].append({**message, "metadata_json": metadata})
        if turn:
            latest = self.store.run_id(document, turn)
        if latest:
            result["runId"] = latest
        return result
