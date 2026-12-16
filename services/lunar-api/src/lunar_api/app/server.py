"""Connect application resources to FastAPI and run the HTTP server."""

import os
from contextlib import asynccontextmanager
from copy import deepcopy

import uvicorn
from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from uvicorn.config import LOGGING_CONFIG

from lunar_api import __version__
from lunar_api.api.auth import register_routes as register_auth_routes
from lunar_api.api.auth.middleware import AuthenticationMiddleware
from lunar_api.api.http import configure_http
from lunar_api.api.routes import register_routes
from lunar_api.api.studio.errors import register_exception_handlers
from lunar_api.common.errors import ServiceError, error_response
from lunar_api.common.execution_log import LOGGER_NAME

from .components import PlatformComponents, UserComponents


def platform_app(components: PlatformComponents) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app):
        async with components.lifespan():
            yield

    settings = components.settings
    app = FastAPI(title="Lunar Agent Platform API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.database = components.database
    app.state.auth = components.auth
    app.state.tenants = components.tenants
    app.state.shared_library = components.shared_library

    @app.exception_handler(RequestValidationError)
    async def invalid_auth_request(request, error):
        if request.url.path.startswith("/api/auth"):
            return JSONResponse({"error": "账号信息格式不正确，请检查后重试。"}, status_code=422)
        return await request_validation_exception_handler(request, error)

    app.add_exception_handler(ServiceError, error_response)
    register_routes(app)
    register_auth_routes(app)
    app.add_middleware(
        AuthenticationMiddleware,
        auth=components.auth,
        tenants=components.tenants,
        origins=settings.origins,
    )
    configure_http(
        app, port=settings.port, origins=settings.origins, public_origin=settings.public_origin
    )
    return app


def user_app(components: UserComponents) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        async with components.lifespan() as resources:
            app.state.documents = resources.documents
            app.state.studio = resources.studio
            app.state.library = resources.library
            yield

    settings = components.settings
    app = FastAPI(title="Lunar Agent Platform API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.database = components.database
    app.state.search = components.search
    app.state.conversations = components.conversations
    app.state.citations = components.citations
    configure_http(
        app, port=settings.port, origins=settings.origins, public_origin=settings.public_origin
    )
    register_exception_handlers(app)
    studio_validation = app.exception_handlers[RequestValidationError]

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        handler = (
            studio_validation
            if request.url.path.startswith("/api/ai-editor/")
            else request_validation_exception_handler
        )
        return await handler(request, error)

    app.add_exception_handler(ServiceError, error_response)
    register_routes(app)
    return app


def _logging_config():
    configuration = deepcopy(LOGGING_CONFIG)
    configuration["formatters"]["execution"] = {"format": "%(message)s"}
    configuration["handlers"]["execution"] = {
        "class": "logging.StreamHandler",
        "formatter": "execution",
        "stream": "ext://sys.stdout",
    }
    configuration["loggers"][LOGGER_NAME] = {
        "handlers": ["execution"],
        "level": "INFO",
        "propagate": False,
    }
    return configuration


def run_server(*, host: str, port: int, reload: bool, postgres_configured: bool):
    uvicorn.run(
        "lunar_api.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
        # Open edit streams must not hold up the development launcher's 5-second shutdown.
        timeout_graceful_shutdown=3,
        log_config=_logging_config(),
        loop=(
            "lunar_api.common.event_loop:selector_loop_factory"
            if postgres_configured and os.name == "nt"
            else "auto"
        ),
    )
