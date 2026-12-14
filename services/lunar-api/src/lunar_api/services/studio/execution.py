"""Studio lifecycle tracking around the existing, real workflow."""

import asyncio

from anyio import CancelScope

from lunar_api.common.blocking import run_blocking
from lunar_api.common.studio.errors import ServiceError
from lunar_api.services.studio.chat_workflow import run_chat


class StudioExecution:
    def __init__(self, store):
        self.store = store

    async def execute(self, body, turn, chat, provider, emit=None, claimed_run=None):
        request_id = body["requestId"]
        reserved = False
        finished = False

        def reserve():
            nonlocal reserved
            _, cached = self.store.reserve(body, turn, claimed_run)
            # Cancellation can arrive before the worker returns its committed reservation.
            reserved = cached is None
            return cached

        async def finalize(request, result):
            nonlocal finished
            await chat.finish(request, turn, result, runs=self.store)
            finished = True

        try:
            cached = await run_blocking(reserve)
            if cached is not None:
                return cached
            result = await run_chat(body, turn, chat, provider, emit, finalize=finalize)
        except asyncio.CancelledError:
            if reserved and not finished:
                with CancelScope(shield=True):
                    await run_blocking(
                        self.store.finish,
                        request_id,
                        error=ServiceError(499, "request-cancelled", "执行已取消。"),
                        cancelled=True,
                    )
            raise
        except ServiceError as error:
            if reserved:
                await run_blocking(self.store.finish, request_id, error=error)
            raise
        except Exception as error:
            if not reserved:
                raise
            failure = ServiceError(502, "provider-failed", "文档任务执行失败。")
            await run_blocking(self.store.finish, request_id, error=failure)
            raise failure from error
        if not finished:
            await run_blocking(self.store.finish, request_id, result=result)
        return result

    def decorate(self, document, value, turn=None):
        # Keep durable run identifiers in history for execution-log lookups.
        result = {**value, "items": []}
        candidates = []
        for message in value["items"]:
            metadata = dict(message.get("metadata_json", {}))
            result["items"].append({**message, "metadata_json": metadata})
            if identity := metadata.get("turnId", turn):
                candidates.append((metadata, self.store.run_id(document, identity)))

        existing = self.store.existing_ids({run_id for _, run_id in candidates})
        latest = None
        for metadata, run_id in candidates:
            if run_id in existing:
                metadata["runId"] = latest = run_id
        if turn:
            latest = self.store.run_id(document, turn)
        if latest:
            result["runId"] = latest
        return result
