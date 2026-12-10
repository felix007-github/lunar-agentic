"""Run the platform's only business API process."""

import argparse
import os
from copy import deepcopy

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from .common.execution_log import LOGGER_NAME
from .config import Settings


def logging_config():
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
        log_config=logging_config(),
        loop=(
            "lunar_api.common.event_loop:selector_loop_factory"
            if defaults.database_url and os.name == "nt"
            else "auto"
        ),
    )


if __name__ == "__main__":
    main()
