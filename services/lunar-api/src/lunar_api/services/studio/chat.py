import asyncio
import hashlib

from lunar_api.common.blocking import run_blocking
from lunar_api.common.studio.errors import ServiceError
from lunar_api.repositories.studio.chat import LocalChatStore
from lunar_api.services.studio.chat_history import (
    bounded_exchange,
    conversation_from_history,
    proposal_edit,
)


def finishes_turn(request, result):
    return request.get("requestMode") != "summary-chunk" and result["kind"] in (
        "message",
        "proposal",
    )


class ChatService:
    def __init__(self, store):
        self.store = store
        self.locks = [asyncio.Lock() for _ in range(128)]

    def lock(self, document, turn):
        value = hashlib.sha256((document + "\0" + turn).encode()).digest()
        return self.locks[int.from_bytes(value[:4]) % len(self.locks)]

    async def list(self, document, before=None):
        return await self.store.list(document, before)

    async def begin(self, document, turn, instruction):
        async with self.lock(document, turn):
            previous = await self.store.get(document, turn + "-user")
            if previous and previous["content"] != instruction:
                raise ServiceError(409, "turn-conflict", "此轮对话已用于另一条指令。")
            user = previous or await self.store.save(
                document,
                turn + "-user",
                {
                    "role": "user",
                    "content": instruction,
                    "status": "pending",
                    "metadata_json": {"turnId": turn},
                },
            )
            return {"items": [user]}

    async def require_user(self, document, turn):
        user = await self.store.get(document, turn + "-user")
        if user is None:
            raise ServiceError(404, "unknown-chat-turn", "对话轮次不存在。")
        return user

    async def prepare(self, request, turn):
        user = await self.store.get(request["documentId"], turn + "-user")
        if user is None or user["content"] != request["instruction"]:
            raise ServiceError(409, "unknown-chat-turn", "请先创建与当前指令对应的对话轮次。")
        if user["status"] != "pending":
            raise ServiceError(409, "chat-turn-finished", "此轮对话已经结束，请重新发送指令。")
        page = await self.store.list(request["documentId"])
        return {**request, "conversation": conversation_from_history(page)}

    async def finish(self, request, turn, result, *, runs=None):
        if not finishes_turn(request, result):
            return
        request_id = request["requestId"]
        document = request["documentId"]
        async with self.lock(document, turn):
            user = await self.require_user(document, turn)
            if await self.store.get(document, turn + "-assistant"):
                raise ServiceError(409, "chat-turn-finished", "此轮对话已经生成结果。")
            proposal = result.get("proposal")
            response = result["message"] if result["kind"] == "message" else proposal["summary"]
            edit = proposal_edit(proposal)
            exchange = bounded_exchange(user["content"], response, edit=edit)
            metadata = {
                "turnId": turn,
                "replyTo": turn + "-user",
                "requestId": request_id,
                "exchange": exchange,
                "exchangeTruncated": exchange["instruction"] != user["content"]
                or exchange["response"] != response
                or exchange.get("edit") != edit,
            }
            if proposal:
                metadata["proposalId"] = proposal["proposalId"]
            messages = (
                (
                    turn + "-assistant",
                    {
                        "role": "assistant",
                        "content": response,
                        "status": "pending" if proposal else "complete",
                        "metadata_json": metadata,
                    },
                ),
                (turn + "-user", {**user, "status": "complete"}),
            )
            if runs is not None and isinstance(self.store, LocalChatStore):
                await self.store.finish_with_run(document, messages, runs, request_id, result)
            else:
                for identity, value in messages:
                    await self.store.save(document, identity, value)
                if runs is not None:
                    await run_blocking(runs.finish, request_id, result=result)

    async def report(self, document, turn, outcome):
        async with self.lock(document, turn):
            user = await self.require_user(document, turn)
            assistant = await self.store.get(document, turn + "-assistant")
            status = outcome["outcome"]
            editing = status in ("accepted", "rejected", "obsolete")
            if editing and (
                not assistant
                or not outcome.get("proposalId")
                or assistant["metadata_json"].get("proposalId") != outcome["proposalId"]
            ):
                raise ServiceError(409, "proposal-mismatch", "编辑结果与当前对话的提案不匹配。")
            if editing and assistant["status"] not in ("pending", status):
                raise ServiceError(409, "outcome-conflict", "该提案已经处理，不能改为另一种结果。")
            if not editing and assistant and assistant["status"] != "pending":
                return {"items": [user, assistant]}
            text = (
                "已停止生成。"
                if status == "stopped"
                else outcome.get("message", "本次请求未完成，请重新发送。")
                if status == "error"
                else assistant["content"]
            )
            metadata = (
                dict(assistant["metadata_json"])
                if assistant
                else {"turnId": turn, "replyTo": turn + "-user"}
            )
            references = (
                metadata.get("nodeReferences", outcome.get("nodeReferences"))
                if status == "accepted"
                else None
            )
            if references is not None:
                metadata["nodeReferences"] = references
            if status == "error":
                metadata["tone"] = "error"
            if editing and "exchange" in metadata:
                if status == "obsolete":
                    metadata.pop("exchange")
                    metadata["obsoleteReason"] = outcome.get("reason", "预览已失效或清理。")
                else:
                    metadata["exchange"] = {**metadata["exchange"], "outcome": status}
            saved = await self.store.save(
                document,
                turn + "-assistant",
                {
                    "role": "assistant",
                    "content": text,
                    "status": status,
                    "metadata_json": metadata,
                },
            )
            completed = await self.store.save(
                document, turn + "-user", {**user, "status": "complete"}
            )
            items = [completed, saved]
            if editing:
                info = {"turnId": turn}
                if status == "accepted":
                    info["tone"] = "success"
                    if references is not None:
                        info["nodeReferences"] = references
                items.append(
                    await self.store.save(
                        document,
                        turn + "-outcome",
                        {
                            "role": "assistant",
                            "status": "complete",
                            "metadata_json": info,
                            "content": "修改已写入编辑器和 SourceDocument。"
                            if status == "accepted"
                            else "预览已失效或清理，未记录人工接受或拒绝。"
                            if status == "obsolete"
                            else "已拒绝这次修改，文档没有变化。",
                        },
                    )
                )
            return {"items": items}
