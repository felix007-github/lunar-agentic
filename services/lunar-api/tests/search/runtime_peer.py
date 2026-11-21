"""Exercise local Search use cases while retaining response-level assertions."""
import httpx
from lunar_api.search.core.protocol import ServiceError

class RuntimePeer:
    def __init__(self, app): self.runtime=app.state.search
    async def __aenter__(self): return self
    async def __aexit__(self,*args): pass
    async def post(self,path,*,json):
        method={'/internal/publish':self.runtime.publish,'/internal/replay':self.runtime.replay,
                '/internal/execute':self.runtime.evaluate,'/internal/rollback':self.runtime.rollback}[path]
        try: return httpx.Response(200,json=await method(json))
        except ServiceError as error: return httpx.Response(error.status,json={'error':error.message})
