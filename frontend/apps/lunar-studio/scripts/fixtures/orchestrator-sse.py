"""Real Orchestrator HTTP stack with a loopback-only controlled model provider."""

import argparse
import json
import socket

import httpx
import uvicorn

from orchestrator.app import create_app
from orchestrator.core.config import Settings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--core-url", required=True)
    parser.add_argument("--origin", required=True)
    args = parser.parse_args()

    class ControlledProvider:
        id = "controlled-browser-test"

        async def respond(self, request, emit=None):
            async with httpx.AsyncClient(timeout=None, trust_env=False) as client:
                async with client.stream(
                    "POST", args.core_url + "/provider", json=request
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        event = json.loads(line)
                        if event["type"] == "result":
                            return event["payload"]
                        if emit:
                            await emit(event["type"], event["payload"])
            raise RuntimeError("Controlled model stream interrupted")

    app = create_app(
        Settings(
            _env_file=None,
            ai_provider="none",
            retrieval_provider="none",
            core_service_base_url=args.core_url + "/api",
            cors_origins=args.origin,
        ),
        provider=ControlledProvider(),
    )
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        print(f"http://127.0.0.1:{listener.getsockname()[1]}", flush=True)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        server.run(sockets=[listener])


if __name__ == "__main__":
    main()
