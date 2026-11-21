"""The browser operates the same persisted strategy service used by chat."""
from fastapi import APIRouter, Request

from lunar_api.loop.core.protocol import ServiceError, read_body
from lunar_api.loop.evolution.playground import Playground


def evolution_router(service):
    router = APIRouter(prefix="/api/rsi/evolution")
    playground = Playground(service)
    service.playground = playground

    @router.get("/playground")
    async def playground_state():
        result = playground.catalog()
        result["preview"].pop("prepared", None)
        return result

    @router.post("/playground")
    async def playground_run(request: Request):
        return await playground.run(await read_body(request))

    @router.get("")
    async def state():
        return service.view()

    @router.post("/runs", status_code=202)
    async def start(request: Request):
        value = await read_body(request)
        if value.get("dataScope") != "synthetic_only":
            raise ServiceError(400, "本版仅支持固定合成案件验证。")
        run = service.start(kind=value.get("kind", "prompt"))
        return {"run": run}

    @router.get("/runs/{identifier}")
    async def detail(identifier: str):
        return service.repository.get_run(identifier)

    @router.post("/runs/{identifier}/recheck")
    async def recheck(identifier: str):
        return {"run": service.recheck_workflow(identifier)}

    @router.post("/rollback")
    async def rollback(request: Request):
        value = await read_body(request)
        if not isinstance(value.get("strategyId"), str) or type(value.get("revision")) is not int:
            raise ServiceError(400, "请提供当前策略及版本。")
        service.repository.rollback(value["strategyId"], value["revision"], "用户主动撤销当前策略。")
        return service.view()

    @router.post("/runs/{identifier}/cancel")
    async def cancel(identifier: str):
        if service.run_id != identifier or not service.task or service.task.done():
            raise ServiceError(409, "该轮验证已结束或不在当前服务中执行。")
        await service.close()
        return service.view()

    return router
