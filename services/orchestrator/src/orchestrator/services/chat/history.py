from ...core.errors import ServiceError
from ...core.text import clip, units
from ...schemas.contracts import validate


def bounded_exchange(instruction, response, outcome="message"):
    instruction = clip(instruction, 6000)
    return {
        "instruction": instruction,
        "response": clip(response, 12000 - units(instruction)),
        "outcome": outcome,
    }


def conversation_from_history(page):
    candidates = []
    truncated = page["has_more"] or any(
        m["metadata_json"].get("exchangeTruncated") is True for m in page["items"]
    )
    for message in page["items"]:
        try:
            exchange = validate("exchange", message["metadata_json"].get("exchange"))
        except ServiceError:
            continue
        expected = "message" if message["status"] == "complete" else message["status"]
        if (
            message["role"] == "assistant"
            and message["status"] in ("complete", "accepted", "rejected")
            and exchange["outcome"] == expected
        ):
            candidates.append(exchange)
    exchanges, characters = [], 0
    for exchange in reversed(candidates):
        size = units(exchange["instruction"]) + units(exchange["response"])
        size += units(exchange.get("edit", {}).get("before", "")) + units(
            exchange.get("edit", {}).get("after", "")
        )
        if len(exchanges) == 6 or characters + size > 12000:
            truncated = True
            if not exchanges:
                exchanges.insert(
                    0,
                    bounded_exchange(
                        exchange["instruction"], exchange["response"], exchange["outcome"]
                    ),
                )
            break
        exchanges.insert(0, exchange)
        characters += size
    return {"exchanges": exchanges, "truncated": truncated}
