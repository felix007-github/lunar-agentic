import logging

import uvicorn

from .core.config import Settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    settings = Settings()
    uvicorn.run("orchestrator.app:create_app", factory=True, host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
