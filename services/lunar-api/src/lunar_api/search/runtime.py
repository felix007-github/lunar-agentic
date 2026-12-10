"""Bind saved executions to the local implementation and its external adapters."""

import hashlib
import json
from importlib.metadata import version
from pathlib import Path

import lunar_gateway

from lunar_api.common import blocking, concurrency, documents, errors, protocol

from . import ports
from .ai import provider
from .infrastructure import tools_client
from .services import (
    agent,
    attachment_context,
    chat,
    conversation_context,
    graph,
    projection,
    recovery,
    tools,
)
from .storage import checkpoints

SUITE_VERSION = "legal-search-scope-2026-11-10.1"


def identity(provider):
    public = provider.public()
    return {
        "model": public.get("model"),
        "host": public.get("host"),
        "provider": public.get("provider"),
        "endpointHash": hashlib.sha256(provider.endpoint.encode()).hexdigest()[:16],
    }


def implementation_version(document_reader=None, *, checkpoint_target=None):
    modules = (
        tools,
        agent,
        graph,
        chat,
        projection,
        provider,
        recovery,
        checkpoints,
        tools_client,
        attachment_context,
        conversation_context,
        blocking,
        concurrency,
        documents,
        errors,
        protocol,
        ports,
    )
    paths = [Path(module.__file__) for module in modules]
    root = Path(__file__).parent
    paths += [
        Path(__file__),
        root / "module.py",
        root.parent / "api/search/routes.py",
        root / "services/service.py",
    ]
    source = b"".join(path.read_bytes().replace(b"\r\n", b"\n") for path in paths)
    backend, checkpoint_engines = checkpoints.checkpoint_backend(checkpoint_target)
    engines = json.dumps(
        {
            "checkpointBackend": backend,
            "dependencies": {
                name: version(name)
                for name in (
                    "langgraph",
                    "langgraph-checkpoint",
                    "langchain-core",
                    "mcp",
                    *checkpoint_engines,
                )
            },
        },
        sort_keys=True,
    ).encode()
    adapter = document_reader.implementation_fingerprint() if document_reader is not None else ""
    return hashlib.sha256(
        source + engines + lunar_gateway.implementation_fingerprint().encode() + adapter.encode()
    ).hexdigest()[:20]
