"""Internal RPC client; does not know model endpoints or credentials."""

import asyncio
import json
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx

from .config import client_configuration
from .errors import AIServiceError
from .identity import IDENTITY_HEADER, ROLE_HEADER
from .identity import validate as validate_identity
from .protocol import MAX_REQUEST_BYTES


class AIClient:
    def __init__(self, base_url=None, token=None, timeout=120, client=None):
        config = client_configuration() if base_url is None or token is None else {}
        self.base_url = (base_url or config["base_url"]).rstrip("/")
        parsed = urlsplit(self.base_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.netloc
            or (parsed.username or parsed.password or parsed.query or parsed.fragment)
        ):
            raise ValueError("LUNAR_AI_URL must be an HTTP(S) service URL.")
        self.token = token or config["token"]
        self.timeout = timeout
        self.client = client
        self.bound_identity = None

    async def identity(self, role):
        value = await self.call("system.identity", {"role": role})
        return validate_identity(value, role=role)

    def bind(self, identity):
        """Return a per-operation client; never mutate a shared caller's pin."""
        descriptor = validate_identity(identity)
        if self.bound_identity is not None and descriptor != self.bound_identity:
            raise AIServiceError(409, "ai-identity-changed", "AI service identity changed.")
        bound = AIClient(self.base_url, self.token, self.timeout, self.client)
        bound.bound_identity = descriptor
        return bound

    @asynccontextmanager
    async def _client(self):
        if self.client is not None:
            yield self.client
        else:
            async with httpx.AsyncClient(follow_redirects=False, timeout=self.timeout) as client:
                yield client

    def _options(self, operation, payload):
        options = {
            "url": self.base_url + "/internal/execute",
            "headers": {"X-Lunar-AI-Token": self.token},
            "json": {"operation": operation, "payload": payload},
            "timeout": self.timeout,
        }
        if self.bound_identity is not None:
            options["headers"].update(
                {
                    ROLE_HEADER: self.bound_identity["role"],
                    IDENTITY_HEADER: self.bound_identity["fingerprint"],
                }
            )
        return options

    @staticmethod
    def _error(value):
        if isinstance(value, dict) and isinstance(value.get("error"), dict):
            error = value["error"]
            if (
                type(error.get("status")) is int
                and 400 <= error["status"] <= 599
                and isinstance(error.get("code"), str)
                and isinstance(error.get("message"), str)
            ):
                raise AIServiceError(
                    error["status"], error["code"], error["message"], details=error.get("details")
                )
        raise AIServiceError(502, "ai-invalid-response", "AI service returned an invalid response.")

    async def call(self, operation, payload, *, enforce_request_limit=False):
        try:
            async with self._client() as client:
                options = self._options(operation, payload)
                if enforce_request_limit:
                    # Measure the exact encoded body, then send that same request.
                    request = await asyncio.to_thread(client.build_request, "POST", **options)
                    if len(request.content) > MAX_REQUEST_BYTES:
                        raise AIServiceError(
                            413, "ai-request-too-large", "AI request is too large."
                        )
                    response = await client.send(request)
                else:
                    response = await client.post(**options)
                if response.is_error:
                    self._error(response.json())
                value = response.json()
                if not isinstance(value, dict) or set(value) != {"result"}:
                    self._error(value)
                return value["result"]
        except (httpx.RequestError, TimeoutError):
            raise AIServiceError(503, "ai-unavailable", "AI service is unavailable.") from None
        except (ValueError, UnicodeError):
            raise AIServiceError(
                502, "ai-invalid-response", "AI service returned an invalid response."
            ) from None

    async def stream(self, operation, payload):
        try:
            async with self._client() as client:
                options = self._options(operation, payload)
                options["json"]["stream"] = True
                async with client.stream("POST", **options) as response:
                    if response.is_error:
                        await response.aread()
                        self._error(response.json())
                    completed = False
                    async for line in response.aiter_lines():
                        if not line:
                            continue
                        value = json.loads(line)
                        if not isinstance(value, dict):
                            self._error(value)
                        if "error" in value:
                            self._error(value)
                        if value.get("type") == "done":
                            completed = True
                            break
                        yield value
                    if not completed:
                        raise AIServiceError(
                            502, "ai-incomplete-stream", "AI stream ended before completion."
                        )
        except (httpx.RequestError, TimeoutError):
            raise AIServiceError(503, "ai-unavailable", "AI service is unavailable.") from None
        except (ValueError, UnicodeError):
            raise AIServiceError(
                502, "ai-invalid-response", "AI service returned an invalid response."
            ) from None
