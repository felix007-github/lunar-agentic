import copy

from fastapi import APIRouter, Request

from lunar_api.loop.core.protocol import ServiceError, read_body
from lunar_api.loop.review.capture import capture_chat
from lunar_api.loop.review.contracts import ISSUES, VERDICTS, validate_record
from lunar_api.loop.review.fixtures import sample_record
from lunar_api.loop.legal.collection import policy


def review_router(repository, store):
    router = APIRouter(prefix="/api/rsi/review")

    @router.get("")
    async def listing(collection: str = 'selected'):
        if collection not in ('selected', 'all', 'skipped', 'validation'):
            raise ServiceError(400, '采集筛选条件无效。')
        items = repository.listing()
        stats = {'total': len(items), 'selected': sum(i['collection']['selected'] for i in items),
                 'validation': sum(i['collection']['category'] == 'validation' for i in items)}
        stats['skipped'] = stats['total'] - stats['selected'] - stats['validation']
        def include(item):
            decision = item['collection']
            return collection == 'all' or (collection == 'selected' and decision['selected']) or (
                collection == 'validation' and decision['category'] == 'validation') or (
                collection == 'skipped' and not decision['selected'] and decision['category'] != 'validation')
        selected = [i for i in items if include(i)]
        if collection == 'selected':
            selected.sort(key=lambda i: {'problem': 0, 'correction': 1, 'manual': 1, 'sample': 2}.get(i['collection']['category'], 3))
        return {"cases": selected, "issueTypes": ISSUES, "verdicts": VERDICTS,
                "collectionStats": stats, "collectionPolicy": policy()}

    @router.get("/sample")
    async def sample():
        return sample_record()

    @router.get("/local-chats")
    async def local_chats():
        return {"conversations": [{"id": c["id"], "title": c["title"], "matterId": c.get("matterId"),
                                    "messageCount": len(c["messages"])} for c in store.state["conversations"]
                                   if any(m["role"] == "assistant" and m.get("content") for m in c["messages"])]}

    @router.post("/import", status_code=201)
    async def ingest(request: Request):
        value = validate_record(await read_body(request))
        if value["source"]["kind"] in ("local_chat", "agent_run"):
            raise ServiceError(400, "本地聊天或 Agent 运行来源仅能由内部采集接口创建。")
        identifier, created = repository.ingest(value)
        return {"case": repository.detail(identifier), "created": created}

    @router.post("/capture", status_code=201)
    async def capture(request: Request):
        value = await read_body(request)
        if store.lock.locked():
            raise ServiceError(409, "聊天请求正在执行，请等待回答完成后再采集快照。")
        async with store.lock:
            chat = next((c for c in store.state["conversations"] if c["id"] == value.get("conversationId")), None)
            if not chat:
                raise ServiceError(404, "本地会话不存在。")
            snapshot = copy.deepcopy(chat)
        record = validate_record(capture_chat(snapshot))
        identifier, created = repository.ingest(record)
        return {"case": repository.detail(identifier), "created": created}

    @router.get("/cases/{identifier}")
    async def detail(identifier: str):
        return repository.detail(identifier)

    @router.get("/requests/{request_id}")
    async def request_detail(request_id: str):
        return repository.for_request(request_id)

    @router.post("/cases/{identifier}/reviews")
    async def review(identifier: str, request: Request):
        return repository.save_review(identifier, await read_body(request))

    @router.post("/cases/{identifier}/regressions", status_code=201)
    async def regression(identifier: str, request: Request):
        value = await read_body(request)
        rid = repository.create_regression(identifier, value.get("expectedRevision"))
        return {"regression": repository.regression(rid), "case": repository.detail(identifier)}

    @router.get("/regressions/{identifier}")
    async def regression_detail(identifier: str):
        return repository.regression(identifier)

    return router
