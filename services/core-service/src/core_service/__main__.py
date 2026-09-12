"""`python -m core_service` / `core` entrypoint: run the dev server."""

from __future__ import annotations

from pathlib import Path

import uvicorn

from .config import settings


SOURCE_DIR = Path(__file__).resolve().parent


def main() -> None:
    uvicorn.run(
        "core_service.app:app",
        host=settings.host,
        port=settings.port,
        reload=settings.reload,
        reload_dirs=[SOURCE_DIR],
    )


if __name__ == "__main__":
    main()
