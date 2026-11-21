"""Run the platform's only business API process."""

import argparse
import os

import uvicorn

from .config import Settings


def main():
    defaults = Settings()
    parser = argparse.ArgumentParser(description="Unified Lunar Agent API")
    parser.add_argument("--host", default=defaults.host)
    parser.add_argument("--port", type=int, default=defaults.port)
    parser.add_argument("--data-dir")
    parser.add_argument("--reload", action=argparse.BooleanOptionalAction, default=False)
    arguments = parser.parse_args()
    os.environ["HOST"] = arguments.host
    os.environ["LUNAR_API_PORT"] = str(arguments.port)
    if arguments.data_dir:
        os.environ["DATA_DIR"] = arguments.data_dir
    uvicorn.run(
        "lunar_api.app:create_app",
        factory=True,
        host=arguments.host,
        port=arguments.port,
        reload=arguments.reload,
    )


if __name__ == "__main__":
    main()
