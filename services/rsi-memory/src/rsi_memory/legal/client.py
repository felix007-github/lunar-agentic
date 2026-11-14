import os
from urllib.parse import urlparse, quote
import httpx
from rsi_memory.core.protocol import ServiceError


class LegalClient:
    def __init__(self,base_url=None,transport=None):
        self.url=(base_url or os.getenv('LEGAL_SEARCH_URL','http://127.0.0.1:4321')).rstrip('/');parsed=urlparse(self.url)
        if parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or parsed.path or parsed.query or parsed.fragment or parsed.username:
            raise ValueError('法律搜索服务需使用本地 HTTP 根地址。')
        self.transport=transport
    async def request(self,path,body=None):
        try:
            async with httpx.AsyncClient(base_url=self.url,timeout=5 if path=='/api/state' else 100,transport=self.transport,follow_redirects=False,headers={'X-Agent-Service':'rsi-memory'}) as client:
                response=await (client.get(path) if body is None else client.post(path,json=body))
                data=response.json()
                if not response.is_success:raise ServiceError(response.status_code,str(data.get('error','业务服务请求失败。')))
                return data
        except (httpx.HTTPError,ValueError) as error:raise ServiceError(503,'无法连接法律搜索服务，请先在 services/legal-search 启动 uv run legal-search。') from error
    async def state(self):return await self.request('/api/state')
    async def execute(self,task_id,skill):return await self.request('/internal/execute',{'taskId':task_id,'skill':skill})
    async def snapshot(self,request_id):return await self.request('/api/searches/'+quote(request_id,safe=''))
    async def replay(self,request_id,skill,version):return await self.request('/internal/replay',{'requestId':request_id,'skill':skill,'replayVersion':version})
