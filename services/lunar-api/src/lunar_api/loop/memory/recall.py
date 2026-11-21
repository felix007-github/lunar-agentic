"""Bounded semantic applicability, after deterministic governance checks."""
import asyncio
from time import monotonic

from lunar_api.loop.memory.governance import exclusion, select

MAX_CANDIDATES = 20
TIMEOUT_SECONDS = 8


async def recall(memories, query, conversation_id, ai, ignore_preferences=False, matter_id=None):
    candidates = [m for m in memories if not exclusion(m, conversation_id, ignore_preferences, matter_id=matter_id)
                  and m.get("conditions") != ["*"]]
    candidates.sort(key=lambda m: ({"global": 0, "matter": 1, "conversation": 2}[m["scope"]],
                    any(word in query.casefold() for word in m.get("conditions", [])),
                    m["createdAt"]), reverse=True)
    candidates = candidates[:MAX_CANDIDATES]
    started = monotonic()
    info = {"mode": "literal", "candidateCount": len(candidates)}
    relevance = None
    if candidates and hasattr(ai, "assess_memories"):
        try:
            relevance = await asyncio.wait_for(ai.assess_memories(query, candidates), TIMEOUT_SECONDS)
            expected = {m["id"] for m in candidates}
            if not isinstance(relevance, dict) or set(relevance) != expected or any(
                not isinstance(v, dict) or type(v.get("applicable")) is not bool
                or not isinstance(v.get("reason"), str) or not 1 <= len(v["reason"].strip()) <= 300
                for v in relevance.values()
            ):
                raise ValueError("Invalid applicability result")
            info["mode"] = "semantic"
        except Exception:
            relevance = None
            info.update(mode="literal_fallback", reason="语义判断超时、失败或格式无效，回退字面匹配")
    found, decisions = select(memories, query, conversation_id, ignore_preferences, relevance=relevance, matter_id=matter_id)
    info["elapsedMs"] = round((monotonic() - started) * 1000)
    return found, decisions, info
