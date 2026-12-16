from fastapi import APIRouter, FastAPI

from lunar_api.api.citations.routes import router as citations_router
from lunar_api.api.library.routes import router as library_router
from lunar_api.api.risks import router as risks_router

from .. import __version__
from . import documents, search, studio

router = APIRouter(tags=["platform"])


@router.get("/health")
async def health():
    return {
        "service": "lunar-api",
        "status": "ok",
        "version": __version__,
        "modules": ["documents", "studio", "search", "citations"],
    }


def register_routes(app: FastAPI) -> None:
    documents.register_routes(app)
    studio.register_routes(app)
    search.register_routes(app)
    app.include_router(citations_router)
    app.include_router(library_router)
    app.include_router(risks_router)
    app.include_router(router)
