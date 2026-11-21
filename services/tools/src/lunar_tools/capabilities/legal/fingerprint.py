"""Portable identity of the code, dataset and engine used for local retrieval."""

import hashlib
import json
import sqlite3
from importlib.metadata import version
from importlib.resources import files

from . import catalog

_IMPLEMENTATION_FILES = ("__init__.py", "catalog.py", "errors.py", "fingerprint.py")
LEGAL_CONTRACT = "legal-tools/v2"


def implementation_fingerprint(rows=None) -> str:
    package = files("lunar_tools.capabilities.legal")
    sources = {}
    for name in _IMPLEMENTATION_FILES:
        # Neither source checkout locations nor platform newline conventions
        # change the identity of the same implementation.
        source = package.joinpath(name).read_text(encoding="utf-8")
        normalized = source.replace("\r\n", "\n").replace("\r", "\n")
        sources[name] = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    # The MCP adapter owns input normalization and forwarding into this
    # capability, so its executable contract is part of retrieval identity too.
    adapter = files("lunar_tools").joinpath("server.py").read_text(encoding="utf-8")
    normalized_adapter = adapter.replace("\r\n", "\n").replace("\r", "\n")
    sources["mcp-adapter/server.py"] = hashlib.sha256(
        normalized_adapter.encode("utf-8")
    ).hexdigest()
    manifest = {
        "contract": LEGAL_CONTRACT,
        "version": version("lunar-tools-service"),
        "sqlite": sqlite3.sqlite_version,
        "sources": sources,
        # Keep list order: equal-ranked FTS results use corpus row order.
        "documents": catalog.documents() if rows is None else rows,
    }
    serialized = json.dumps(
        manifest,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
