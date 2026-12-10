"""Shared validation and error handling for account routes."""

from fastapi.routing import APIRoute

from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import read_body
from lunar_api.storage.database import DATABASE_ERRORS


class AuthRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except DATABASE_ERRORS:
                raise ServiceError(503, "登录服务暂不可用，请稍后重试。") from None

        return handle


async def read_account_body(request, *, required=(), optional=()):
    body = await read_body(request)
    if set(body) - set(required) - set(optional) or set(required) - set(body):
        raise ServiceError(400, "请提交完整且有效的账号信息。")
    return body


def require_actor(request):
    actor = getattr(request.state, "user", None)
    if actor is None:
        raise ServiceError(401, "请先登录。")
    return actor
