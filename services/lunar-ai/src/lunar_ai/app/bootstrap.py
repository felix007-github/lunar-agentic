"""Run the internal AI worker on the local loopback interface."""

import argparse
import os

from lunar_ai.config import Settings

from .components import Context
from .server import build_application, run_server


def create_app(settings=None, *, overrides=None):
    settings = settings or Settings()
    return build_application(Context(settings, overrides=overrides), overrides=overrides)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int)
    options = parser.parse_args(argv)
    if options.port is not None:
        os.environ["LUNAR_AI_PORT"] = str(options.port)
    settings = Settings()
    run_server(create_app(settings), port=settings.port)
