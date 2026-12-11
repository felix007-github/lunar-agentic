"""Startup identities and request pins for independently running AI workers."""

import copy
import hashlib
import hmac
import json
import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import urlsplit

from . import __version__
from .errors import AIServiceError

PROTOCOL = "lunar-ai-identity/v1"
ROLE_HEADER = "X-Lunar-AI-Role"
IDENTITY_HEADER = "X-Lunar-AI-Identity"
_DIGEST = re.compile(r"[0-9a-f]{64}")


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def implementation_fingerprint():
    """Capture source, bundled prompts/contracts and runtime versions once at startup."""
    root = Path(__file__).resolve().parent
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in (".py", ".json"):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    dependencies = {}
    for name in (
        "httpx",
        "httpcore",
        "fastapi",
        "pydantic",
        "jsonschema",
        "python-dotenv",
        "langchain-core",
        "langchain-text-splitters",
    ):
        try:
            dependencies[name] = version(name)
        except PackageNotFoundError:
            dependencies[name] = None
    digest.update(_json({"version": __version__, "dependencies": dependencies}))
    return digest.hexdigest()


def describe(role, config, implementation, token, *, model=None, retrieval_config=None):
    endpoint = str(
        getattr(model, "endpoint", None)
        or config.get("AI_GATEWAY_ENDPOINT")
        or config.get("AI_BASE_URL")
        or ""
    ).rstrip("/")
    parsed = urlsplit(endpoint)
    hostname = parsed.hostname
    host = hostname
    if hostname and parsed.port is not None:
        host = f"{hostname}:{parsed.port}"
    public = {
        "configured": bool(endpoint and config.get("AI_MODEL"))
        and (role != "studio" or config.get("AI_PROVIDER", "none") == "gateway"),
        "model": config.get("AI_MODEL") or None,
        "provider": "OpenAI-compatible Gateway",
        "host": host,
        "endpointHash": hashlib.sha256(endpoint.encode()).hexdigest()[:16],
    }
    if model is not None and callable(getattr(model, "public", None)):
        supplied = model.public()
        if isinstance(supplied, dict):
            for key in ("configured", "model", "provider"):
                if key in supplied:
                    public[key] = supplied[key]
    configuration = {
        "role": role,
        "endpoint": endpoint,
        "model": public["model"],
        "configured": public["configured"],
        "provider": config.get("AI_PROVIDER", "none") if role == "studio" else "gateway",
        "key": config.get("AI_GATEWAY_TENANT_KEY") or config.get("AI_API_KEY") or "",
        "timeout": config.get("AI_TIMEOUT_MS") or (60000 if role == "studio" else 120000),
        "retries": config.get("AI_MAX_RETRIES", 2) if role == "studio" else 0,
        "retrieval": {
            key: value
            for key, value in (retrieval_config if retrieval_config is not None else config).items()
            if key.startswith(("AI_EMBEDDING_", "QDRANT_", "RETRIEVAL_"))
        }
        if role == "studio" or retrieval_config is not None
        else {},
    }
    # The internal credential keys this digest so the descriptor cannot be used
    # to guess a provider credential. No upstream secret leaves this process.
    config_digest = hmac.new(token.encode(), _json(configuration), hashlib.sha256).hexdigest()
    descriptor = {
        "protocolVersion": PROTOCOL,
        "role": role,
        "implementationFingerprint": implementation,
        "configurationFingerprint": config_digest,
        "model": public,
    }
    descriptor["fingerprint"] = hashlib.sha256(_json(descriptor)).hexdigest()
    return descriptor


def validate(value, *, role=None):
    if (
        not isinstance(value, dict)
        or set(value)
        != {
            "protocolVersion",
            "role",
            "implementationFingerprint",
            "configurationFingerprint",
            "fingerprint",
            "model",
        }
        or value.get("protocolVersion") != PROTOCOL
        or value.get("role") not in ("search", "studio")
        or (role is not None and value["role"] != role)
        or any(
            not isinstance(value.get(key), str) or _DIGEST.fullmatch(value[key]) is None
            for key in ("implementationFingerprint", "configurationFingerprint", "fingerprint")
        )
    ):
        raise AIServiceError(502, "ai-invalid-identity", "AI service identity is invalid.")
    public = value["model"]
    if (
        not isinstance(public, dict)
        or set(public) != {"configured", "model", "provider", "host", "endpointHash"}
        or type(public.get("configured")) is not bool
        or (public.get("model") is not None and not isinstance(public["model"], str))
        or not isinstance(public.get("provider"), str)
        or (public.get("host") is not None and not isinstance(public["host"], str))
        or not isinstance(public.get("endpointHash"), str)
        or re.fullmatch(r"[0-9a-f]{16}", public["endpointHash"]) is None
    ):
        raise AIServiceError(502, "ai-invalid-identity", "AI service model identity is invalid.")
    expected = hashlib.sha256(
        _json({k: v for k, v in value.items() if k != "fingerprint"})
    ).hexdigest()
    if not hmac.compare_digest(expected, value["fingerprint"]):
        raise AIServiceError(502, "ai-invalid-identity", "AI service identity is inconsistent.")
    return copy.deepcopy(value)


def operation_role(operation, payload):
    if operation.startswith("model.") or operation == "system.identity":
        return payload.get("role")
    if operation.startswith("search."):
        return "search"
    if operation.startswith(("studio.", "retrieval.")):
        return "studio"
    return None
