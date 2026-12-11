"""Bind capabilities to FastAPI and run the local HTTP server."""

import uvicorn
from fastapi import FastAPI

from lunar_ai import __version__
from lunar_ai.api.internal import register_routes

from .components import assemble_operations


def build_application(context, *, overrides=None):
    app = FastAPI(
        title="Lunar AI internal service",
        version=__version__,
        lifespan=context.lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.context = context
    operations = assemble_operations(context, overrides=overrides)
    app.state.operations = operations
    register_routes(app, context, operations)
    return app


def run_server(app, *, port):
    uvicorn.run(app, host="127.0.0.1", port=port)
