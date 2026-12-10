"""Controlled real HTTP fixture, launched only with an explicit test control file."""

import argparse
import json
import time
from pathlib import Path
from runpy import run_path

import uvicorn
from lunar_tools.capabilities.legal import CatalogError, DocumentCatalog
from lunar_tools.server import create_http_app


class ControlledCatalog(DocumentCatalog):
    def __init__(self, control):
        self.control = control
        configuration = json.loads(control.read_text(encoding="utf-8"))
        rows = (
            []
            if configuration.get("empty")
            else run_path(str(Path(__file__).with_name("fixtures.py")))[
                "sample_documents"
            ]()
        )
        if rows and configuration.get("variant"):
            rows[0]["text"] += " " + configuration["variant"]
        super().__init__(rows)

    def before(self, operation):
        configuration = json.loads(self.control.read_text(encoding="utf-8"))
        with self.control.with_suffix(".calls.jsonl").open(
            "a", encoding="utf-8"
        ) as output:
            output.write(
                json.dumps({"operation": operation, "time": time.time()}) + "\n"
            )
        if configuration.get("delay_operation") == operation:
            time.sleep(configuration.get("delay_seconds", 1))
        if configuration.get("error_operation") == operation:
            raise CatalogError("Controlled Tools capability failure")

    def search(self, *args, **kwargs):
        self.before("search")
        return super().search(*args, **kwargs)

    def get(self, *args, **kwargs):
        self.before("get")
        return super().get(*args, **kwargs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--control", type=Path, required=True)
    arguments = parser.parse_args()
    uvicorn.run(
        create_http_app(arguments.port, catalog=ControlledCatalog(arguments.control)),
        host="127.0.0.1",
        port=arguments.port,
        log_level="warning",
    )
