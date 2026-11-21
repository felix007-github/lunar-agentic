from fastapi import APIRouter, Request

from lunar_api.loop.core.protocol import ServiceError, read_body
from lunar_api.loop.core.protocol import required_text


def legal_router(service):
    router=APIRouter(prefix="/api/rsi/legal")

    @router.get("")
    async def state():return await service.view()

    @router.post("/runs",status_code=202)
    async def start(request:Request):
        value=await read_body(request)
        if value.get('dataScope')=='selected_request':
            identifier=required_text(value.get('sourceReviewId'),'审核记录编号',160)
            fingerprint=required_text(value.get('expectedFingerprint'),'快照指纹',64)
            revision=value.get('expectedReviewRevision')
            if type(revision) is not int or revision<0:raise ServiceError(400,'请提供当前审核版本。')
            return {'run':await service.start(identifier,fingerprint,revision)}
        if value.get("dataScope")!="synthetic_only" or value.get('sourceReviewId'):raise ServiceError(400,"请选择固定合成场景或一条实际业务请求。")
        return {"run":await service.start()}

    @router.get('/reviews/{identifier}')
    async def review_source(identifier:str):return await service.review_view(identifier)

    @router.get("/runs/{identifier}")
    async def detail(identifier:str):return service.repository.run(identifier)

    @router.post("/runs/{identifier}/cancel")
    async def cancel(identifier:str):
        if identifier!=service.run_id or not service.task or service.task.done():raise ServiceError(409,"本轮已结束。")
        await service.close();return service.repository.run(identifier)

    @router.post("/rollback")
    async def rollback(request:Request):
        value=await read_body(request)
        if service.lock.locked() or service.task and not service.task.done():raise ServiceError(409,"请先结束当前执行。")
        if not isinstance(value.get("skillId"),str) or type(value.get("revision")) is not int:raise ServiceError(400,"请提供当前 skill 和版本。")
        return await service.rollback(value["skillId"],value["revision"])

    return router
