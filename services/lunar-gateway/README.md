# Lunar Gateway

This backend shared library lives directly in `services/lunar-gateway`, alongside
the independently running services under `services/`. The distribution is
`lunar-gateway` version `0.1.0`, with the import namespace `lunar_gateway`.
Callers import it into their own process; it has no separate startup command or port.

`lunar-gateway` / `lunar_gateway` is a small Python HTTP/SSE library used by
the Studio, Legal Search and RSI model adapters. It contains no Agent framework,
ASGI application, prompts, business persistence or MCP capabilities.

Callers explicitly provide `GatewayConfig` and `ResponsePolicy`. The latter keeps
response size units, empty text, finish reasons, SSE fallback, choice indices,
event EOF and total timeout behavior visible. Retries stop once a successful
stream connection has opened; cancellation always propagates. Injected clients
remain owned by the caller. For an owned client, use `async with` or `aclose()`.

`GatewayError` exposes only a category, kind, safe reason and optional HTTP status.
Service wrappers choose their public HTTP envelopes and localized messages.
`implementation_fingerprint()` hashes normalized source, distribution and
dependency versions without configuration, credentials or installation paths.

`load_config(local_env_file, environ=...)` requires an explicit file. Relative
`AI_ENV_FILE` references inside dotenv files resolve against the declaring file;
cycles and chains longer than four files fail. An environment `AI_ENV_FILE`
reference overrides local values, then ordinary environment values take priority.
No business configuration file is discovered automatically.

```powershell
uv sync --locked
uv run --locked pytest -q
uv run --locked ruff check .
uv build --offline
```
