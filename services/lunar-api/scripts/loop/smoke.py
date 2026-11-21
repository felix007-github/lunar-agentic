"""Real model integration check; creates demo chats and incurs model usage."""

import asyncio
import json
import sys
from pathlib import Path

import httpx

# Support both `python scripts/loop/smoke.py` and `python -m scripts.loop.smoke`.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lunar_api.loop.core.protocol import iter_events
from lunar_api.config import Settings


async def main():
    settings = Settings()
    base = f"http://127.0.0.1:{settings.port}"
    headers = {"Origin": settings.origins[0]}
    async with httpx.AsyncClient(base_url=base, headers=headers, timeout=180) as client:

        async def post(path, value=None):
            response = await client.post(path, json=value or {})
            response.raise_for_status()
            return response.json()

        async def stream(path, value):
            result, deltas = None, 0
            async with client.stream("POST", path, json=value) as response:
                response.raise_for_status()
                async for kind, text in iter_events(response.aiter_lines()):
                    item = json.loads(text)
                    if kind == "error":
                        raise RuntimeError(item["error"])
                    if kind == "stage":
                        print(item["text"], flush=True)
                    if kind == "delta":
                        deltas += 1
                    if kind == "done":
                        result = item
            assert result is not None, "Missing final event"
            return {**result, "deltas": deltas}

        state = (await client.get("/api/rsi/state")).json()
        assert state["ai"]["configured"], "Model configuration is missing"
        if "--resume" in sys.argv:
            chat = next(
                c
                for c in state["conversations"]
                if any(
                    m["role"] == "assistant" and m["status"] == "complete" for m in c["messages"]
                )
            )
            first = {
                "assistant": next(
                    m
                    for m in reversed(chat["messages"])
                    if m["role"] == "assistant" and m["status"] == "complete"
                ),
                "deltas": 0,
            }
            print("Resuming the newest completed demo answer.", flush=True)
        else:
            chat = (await post("/api/rsi/conversations"))["conversation"]
            first = await stream(
                "/api/rsi/chat",
                {
                    "conversationId": chat["id"],
                    "message": "给刚接触 AI 的前端工程师解释一下，Agent Memory 是什么，有什么用？",
                    "useMemory": False,
                },
            )
        assert len(first["assistant"]["content"]) > 30
        print(
            f"Live Python chat: {len(first['assistant']['content'])} chars, {first['deltas']} chunks.",
            flush=True,
        )
        learned = await stream(
            "/api/rsi/learn",
            {
                "conversationId": chat["id"],
                "messageId": first["assistant"]["id"],
                "feedback": "回答太长。请记住我的长期偏好：解释技术概念时，默认只输出一句话结论，加三个短要点，总计不超过150个汉字；除非我明确要求展开。不要追问我要不要看更多。",
            },
        )
        if learned.get("skipped"):
            print("Model declined to create a durable memory: " + learned["reason"])
            return 2
        proposal = learned["proposal"]
        score = proposal["judgment"]
        print(
            f"Live reflection: {score['before']} -> {score['after']}; passed={score['passed']}",
            flush=True,
        )
        if not score["passed"]:
            print("Candidate stayed inactive; review the actual model judgment in the UI.")
            return 2
        active = await post(
            "/api/rsi/activate",
            {
                "proposalId": proposal["id"],
                "key": "smoke.response." + chat["id"],
                "conditions": ["RAG", "解释"],
                "ttlDays": 1,
            },
        )
        activated = next(p for p in active["proposals"] if p["id"] == proposal["id"])
        memory = next(m for m in active["memories"] if m["id"] == activated["memoryId"])
        assert memory["active"] and memory["scope"] == "global"
        next_chat = (await post("/api/rsi/conversations"))["conversation"]
        answer = await stream(
            "/api/rsi/chat", {"conversationId": next_chat["id"], "message": "RAG 是什么？"}
        )
        assert memory["id"] in answer["assistant"]["memoryIds"]
        assert memory["lesson"] in str(answer["assistant"]["trace"]["messages"])
        print(
            "Python gateway, reflection, replay, judgment and cross-chat memory passed.", flush=True
        )
        return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(asyncio.run(main()))
