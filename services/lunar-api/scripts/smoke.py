"""Read-only model smoke, or a dedicated three-chunk retrieval smoke index."""

import argparse
import json

import httpx

from lunar_api.studio.core.config import Settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retrieval", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    root = f"http://127.0.0.1:{settings.port}"
    with httpx.Client(timeout=90) as client:
        health = client.get(root + "/health")
        health.raise_for_status()
        if not args.retrieval:
            body = {
                "protocolVersion": "lunar-ai-edit/v1",
                "offsetUnit": "utf16-code-unit",
                "requestId": "smoke-request",
                "conversationId": "smoke",
                "documentId": "smoke",
                "baseVersion": {"generation": 0, "revision": 0},
                "instruction": "你好，请简短回复。",
                "requestMode": "scope-resolution",
                "allowedOperations": ["replace_text"],
                "context": {"selection": {"kind": "none"}},
            }
            response = client.post(root + "/api/ai-editor/chat", json=body)
            response.raise_for_status()
            result = response.json()
            if result["kind"] != "message":
                raise RuntimeError("Gateway did not return a direct greeting")
            print(
                json.dumps(
                    {
                        "service": health.json()["service"],
                        "kind": result["kind"],
                        "message": result["message"],
                    },
                    ensure_ascii=True,
                )
            )
            return
        identity = {
            "protocolVersion": "lunar-ai-retrieval/v1",
            "conversationId": "orchestrator-smoke",
            "documentId": "orchestrator-smoke",
            "baseVersion": {"generation": 0, "revision": 0},
        }
        chunks = [
            {
                "chunkId": "licence",
                "tagName": "p",
                "text": "The Minister may revoke the licence after notice.",
            },
            {
                "chunkId": "appeal",
                "tagName": "h2",
                "text": "Section 116: Minister decision on appeal.",
            },
            {
                "chunkId": "other",
                "tagName": "p",
                "text": "Interpretation and commencement provisions.",
            },
        ]
        response = client.post(
            root + "/api/ai-editor/retrieval/index", json={**identity, "chunks": chunks}
        )
        response.raise_for_status()
        results = []
        for instruction in ("找到可以撤销许可证的条款", "Section 116 appeal"):
            response = client.post(
                root + "/api/ai-editor/retrieval/search",
                json={**identity, "instruction": instruction, "limit": 2},
            )
            response.raise_for_status()
            results.append(response.json()["hits"])
        if results[0][0]["chunkId"] != "licence" or results[1][0]["chunkId"] != "appeal":
            raise RuntimeError("Retrieval smoke ranks are unexpected")
        print(
            json.dumps(
                {
                    "service": health.json()["service"],
                    "multilingual": results[0][0],
                    "lexical": results[1][0],
                }
            )
        )


if __name__ == "__main__":
    main()
