from fastapi import APIRouter, Request

from lunar_api.loop.core.protocol import ServiceError, read_body


def evaluations_router(service):
    router = APIRouter(prefix='/api/rsi/evaluations')

    @router.get('/catalog')
    async def catalog():
        return await service.catalog()

    @router.get('/runs')
    async def listing():
        return {'items': service.repository.listing()}

    @router.get('/runs/{identifier}')
    async def detail(identifier: str):
        return service.repository.detail(identifier)

    @router.post('/runs', status_code=202)
    async def start(request: Request):
        return {'run': await service.start(await read_body(request))}

    @router.post('/runs/{identifier}/cancel')
    async def cancel(identifier: str, request: Request):
        if await read_body(request):
            raise ServiceError(400, '取消评测只接受空对象。')
        return {'run': await service.cancel(identifier)}

    return router
