"""Bounded experiments on the production summary pipeline, without user state writes."""

import asyncio
import hashlib
import json
import time
from copy import deepcopy
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from jsonschema import Draft202012Validator
from lunar_gateway import implementation_fingerprint

from ..core.errors import ServiceError
from ..infrastructure.gateway import GatewayClient
from .gateway.prompts import resources
from .gateway.provider import GatewayProvider

VERSION = "studio-evaluator/v1"
TIMEOUT_SECONDS = 120
PARAMETERS = {"transportRetries": 0, "temperature": None, "seed": None}
STRATEGIES = [
    {"id": "direct", "label": "Direct summary", "maxCalls": 3},
    {"id": "map_reduce", "label": "Two ordered chunks and reduce", "maxCalls": 9},
]
PACKAGE = Path(__file__).parents[1]


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def sources():
    paths = [
        Path(__file__),
        PACKAGE / "__init__.py",
        PACKAGE / "api/routes/evaluations.py",
        PACKAGE / "api/streams.py",
        PACKAGE / "core/config.py",
        PACKAGE / "core/errors.py",
        PACKAGE / "core/text.py",
        PACKAGE / "infrastructure/gateway.py",
        *(
            PACKAGE / "services/gateway" / name
            for name in ("provider.py", "prompts.py", "prompts.json", "output.py", "operations.py")
        ),
        PACKAGE / "schemas/contracts/provider_result.json",
        PACKAGE / "schemas/contracts/edit_request.json",
        PACKAGE / "schemas/contracts/model_output.json",
        PACKAGE / "schemas/contracts.py",
        PACKAGE / "schemas/node_operations.py",
    ]
    return {
        path.relative_to(PACKAGE).as_posix(): hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        for path in paths
    }


def catalog(settings):
    endpoint = settings.ai_gateway_endpoint
    configured = bool(
        settings.ai_provider == "gateway"
        and endpoint
        and not endpoint.username
        and not endpoint.password
        and not endpoint.query
        and not endpoint.fragment
        and settings.ai_gateway_tenant_key
        and settings.ai_gateway_tenant_key.get_secret_value()
        and settings.ai_model
    )
    endpoint_hash = hashlib.sha256(str(endpoint).rstrip("/").encode()).hexdigest()
    names = [settings.ai_model or "unconfigured"]
    names.extend(item.strip() for item in settings.evaluation_models.split(",") if item.strip())
    models = []
    for name in dict.fromkeys(names):
        identifier = (
            "current" if not models else "model-" + hashlib.sha256(name.encode()).hexdigest()[:12]
        )
        identity = {
            "id": identifier,
            "label": name,
            "model": name,
            "revision": settings.evaluation_model_revision,
            "configured": configured,
        }
        models.append(
            {
                **identity,
                "fingerprint": digest(
                    {**identity, "endpointHash": endpoint_hash, "parameters": PARAMETERS}
                ),
            }
        )
    return {
        "schemaVersion": VERSION,
        "fingerprint": digest(
            {
                "schemaVersion": VERSION,
                "sources": sources(),
                "models": models,
                "prompts": resources(),
                "parameters": PARAMETERS,
                "strategies": STRATEGIES,
                "timeoutSeconds": TIMEOUT_SECONDS,
                "gatewayTimeoutMs": settings.ai_timeout_ms,
                "dependencies": {name: version(name) for name in ("httpx", "jsonschema")},
                "modelGateway": implementation_fingerprint(),
            }
        ),
        "models": models,
        "strategies": deepcopy(STRATEGIES),
        "maxPromptChars": 1600,
        "timeoutSeconds": TIMEOUT_SECONDS,
        "parameters": deepcopy(PARAMETERS),
    }


def invalid():
    return ServiceError(400, "invalid-evaluation-request", "The evaluation request is invalid.")


def text(value, maximum):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum


def valid_input(value):
    if not isinstance(value, dict) or set(value) != {"documentStructure"}:
        return False
    structure = value["documentStructure"]
    if not isinstance(structure, dict) or set(structure) != {"version", "blocks"}:
        return False
    blocks = structure.get("blocks")
    if structure.get("version") != "semantic-blocks/v1" or not isinstance(blocks, list):
        return False
    if not 1 <= len(blocks) <= 16:
        return False
    schema = json.loads((PACKAGE / "schemas/contracts/edit_request.json").read_text("utf-8"))
    block_schema = schema["properties"]["context"]["properties"]["documentStructure"]["properties"][
        "blocks"
    ]["items"]
    validator = Draft202012Validator(block_schema)
    if any(not validator.is_valid(block) for block in blocks):
        return False
    identifiers = [block["blockId"] for block in blocks]
    if len(set(identifiers)) != len(identifiers):
        return False
    return sum(len(block.get(key, "")) for block in blocks for key in ("text", "latex")) <= 16000


def preflight(settings, body):
    required = {
        "executionId",
        "caseId",
        "inputHash",
        "expectedExecutorFingerprint",
        "expectedModelFingerprint",
        "input",
        "variant",
        "maxCalls",
    }
    if not isinstance(body, dict) or set(body) != required:
        raise invalid()
    if not text(body["executionId"], 160) or not text(body["caseId"], 160):
        raise invalid()
    for field in ("inputHash", "expectedExecutorFingerprint", "expectedModelFingerprint"):
        if (
            not isinstance(body[field], str)
            or len(body[field]) != 64
            or any(char not in "0123456789abcdef" for char in body[field])
        ):
            raise invalid()
    variant = body["variant"]
    if (
        not isinstance(variant, dict)
        or set(variant) != {"modelId", "prompt", "strategyId"}
        or not text(variant["modelId"], 200)
        or not text(variant["prompt"], 1600)
        or variant["strategyId"] not in ("direct", "map_reduce")
        or type(body["maxCalls"]) is not int
        or not valid_input(body["input"])
    ):
        raise invalid()
    minimum, maximum = (1, 3) if variant["strategyId"] == "direct" else (3, 9)
    if not minimum <= body["maxCalls"] <= maximum:
        raise invalid()
    if (
        variant["strategyId"] == "map_reduce"
        and len(body["input"]["documentStructure"]["blocks"]) < 2
    ):
        raise invalid()
    try:
        input_hash = digest(body["input"])
    except (ValueError, UnicodeError):
        raise invalid() from None
    if input_hash != body["inputHash"]:
        raise invalid()
    identity = catalog(settings)
    model = next((entry for entry in identity["models"] if entry["id"] == variant["modelId"]), None)
    if model is None:
        raise invalid()
    if (
        body["expectedExecutorFingerprint"] != identity["fingerprint"]
        or body["expectedModelFingerprint"] != model["fingerprint"]
    ):
        raise ServiceError(409, "evaluation-identity-changed", "The evaluator identity changed.")
    if not model["configured"]:
        raise ServiceError(503, "evaluation-unavailable", "The evaluation model is not configured.")
    return model, identity


def usage_of(value):
    usage = value.get("usage")
    if not isinstance(usage, dict):
        return None
    keys = {
        "inputTokens": "prompt_tokens",
        "outputTokens": "completion_tokens",
        "totalTokens": "total_tokens",
    }
    if not all(type(usage.get(key)) is int and usage[key] >= 0 for key in keys.values()):
        return None
    return {target: usage[source] for target, source in keys.items()}


class RecordingHTTP:
    """Records the actual post boundary, including repair calls, with no hidden retries."""

    def __init__(self, client, budget):
        self.client, self.budget, self.stage = client, budget, "direct"
        self.attempts = []

    async def post(self, *args, **kwargs):
        if len(self.attempts) >= self.budget:
            raise ServiceError(
                502, "evaluation-budget-exhausted", "The model call budget was exhausted."
            )
        attempt = {
            "index": len(self.attempts) + 1,
            "stage": self.stage,
            "status": "running",
            "startedAt": datetime.now(UTC).isoformat(),
            "elapsedMs": 0,
            "messages": deepcopy(kwargs["json"]["messages"]),
            "output": None,
            "usage": None,
        }
        self.attempts.append(attempt)
        started = time.monotonic()
        try:
            response = await self.client.post(*args, **kwargs)
            attempt["status"] = "failed" if response.is_error else "completed"
            try:
                value = response.json()
                raw = value.get("choices", [{}])[0].get("message", {}).get("content")
                if isinstance(raw, str):
                    attempt["output"] = {
                        "text": raw[:20000],
                        "truncated": len(raw) > 20000,
                        "originalCharacters": len(raw),
                        "sha256": hashlib.sha256(raw.encode()).hexdigest(),
                    }
                attempt["usage"] = usage_of(value)
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                attempt["status"] = "failed"
            return response
        except asyncio.CancelledError:
            attempt["status"] = "cancelled"
            raise
        except Exception:
            attempt["status"] = "failed"
            raise
        finally:
            attempt["elapsedMs"] = round((time.monotonic() - started) * 1000)


async def workflow(provider, recorder, body):
    blocks = body["input"]["documentStructure"]["blocks"]
    instruction = body["variant"]["prompt"]
    direct = body["variant"]["strategyId"] == "direct"
    midpoint = (len(blocks) + 1) // 2
    chunks = [blocks] if direct else [blocks[:midpoint], blocks[midpoint:]]
    parts = []
    for index, chunk in enumerate(chunks, 1):
        recorder.stage = "direct" if direct else f"map:{index}"
        result = await provider.summary(
            {
                "requestMode": "summary-chunk",
                "instruction": instruction,
                "summaryChunk": {"chunkIndex": index, "totalChunks": len(chunks)},
                "context": {
                    "documentStructure": {
                        "version": "semantic-blocks/v1",
                        "blocks": chunk,
                        "truncated": False,
                    }
                },
            }
        )
        if result.get("kind") != "summary-chunk":
            raise ServiceError(
                502, "evaluation-invalid-summary", "The model did not produce a valid summary."
            )
        parts.append({key: value for key, value in result.items() if key != "kind"})
    if direct:
        return {
            "title": "Content Summary",
            "overview": parts[0]["overview"],
            "keyPoints": parts[0]["keyPoints"],
        }
    recorder.stage = "reduce"
    result = await provider.summary(
        {
            "requestMode": "summary-reduce",
            "instruction": instruction,
            "context": {"documentSummaryParts": parts},
            "protocolVersion": "lunar-ai-edit/v1",
            "offsetUnit": "utf16-code-unit",
            "requestId": body["executionId"],
            "baseVersion": {"generation": 0, "revision": 0},
        }
    )
    if result.get("kind") != "proposal":
        raise ServiceError(
            502, "evaluation-invalid-summary", "The model did not produce a valid summary."
        )
    return result["proposal"]["operations"][0]["value"]


async def execute(settings, http, body, model, identity):
    started = time.monotonic()
    recorder = RecordingHTTP(http, body["maxCalls"])
    isolated = settings.model_copy(update={"ai_model": model["model"], "ai_max_retries": 0})
    provider = GatewayProvider(GatewayClient(isolated, recorder))
    summary, error = None, None
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            summary = await workflow(provider, recorder, body)
    except TimeoutError:
        error = {"code": "evaluation-timeout", "message": "The evaluation deadline was exceeded."}
    except ServiceError as exc:
        error = {"code": exc.code, "message": exc.message}
    except Exception:
        error = {"code": "evaluation-failed", "message": "The evaluation could not complete."}
    try:
        unchanged = catalog(settings)["fingerprint"] == identity["fingerprint"]
    except Exception:
        unchanged = False
    if not unchanged:
        error = {
            "code": "evaluation-identity-changed",
            "message": "The evaluator identity changed during execution.",
        }
    attempts = recorder.attempts
    usage = all(attempt["usage"] is not None for attempt in attempts) and bool(attempts)
    return {
        "executionId": body["executionId"],
        "caseId": body["caseId"],
        "inputHash": body["inputHash"],
        "executorFingerprint": identity["fingerprint"],
        "modelFingerprint": model["fingerprint"],
        "status": "failed" if error else "completed",
        "summary": None if error else summary,
        "attempts": attempts,
        "metrics": {
            "modelCalls": len(attempts),
            "elapsedMs": round((time.monotonic() - started) * 1000),
            **{
                key: sum(attempt["usage"][key] for attempt in attempts) if usage else None
                for key in ("inputTokens", "outputTokens", "totalTokens")
            },
            "cost": None,
        },
        **({"error": error} if error else {}),
    }


class LocalExecutor:
    """In-process evaluator port; no HTTP loopback or user document writes."""

    def __init__(self, settings, http_client):
        self.settings, self.http_client = settings, http_client

    async def catalog(self):
        return catalog(self.settings)

    async def execute(self, body):
        model, identity = preflight(self.settings, body)
        return await execute(self.settings, self.http_client, body, model, identity)
