"""Typed local boundary to Search; never calls this process over HTTP."""
from lunar_api.loop.core.protocol import ServiceError
from lunar_api.search.core.protocol import ServiceError as SearchError


class LegalClient:
    url = 'in-process:search'

    def __init__(self, runtime=None):
        self.runtime = runtime

    async def _call(self, name, *args):
        if self.runtime is None:
            raise ServiceError(503, '法律搜索模块尚未组合。')
        try:
            return await getattr(self.runtime, name)(*args)
        except SearchError as error:
            raise ServiceError(error.status, error.message) from error

    async def state(self):
        state = await self._call('state')
        if state.get('toolService', {}).get('online') is False:
            raise ServiceError(503, 'Tools 能力服务不可用，请先启动或检查 services/tools。')
        return state

    async def execute(self, task_id, skill):
        return await self._call('evaluate', {'taskId': task_id, 'skill': skill})

    async def snapshot(self, request_id):
        return await self._call('snapshot', request_id)

    async def publish(self, body):
        return await self._call('publish', body)

    async def rollback(self, body):
        return await self._call('rollback', body)

    async def replay(self, request_id, skill, version):
        return await self._call('replay', {'requestId': request_id, 'skill': skill, 'replayVersion': version})
