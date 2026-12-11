from lunar_api.common.studio.errors import ServiceError
from lunar_api.common.studio.text import clip, units
from lunar_api.schemas.studio.contracts import validate


def bounded_exchange(instruction, response, outcome="message", edit=None):
    instruction = clip(instruction, 6000)
    excerpt = {key: clip(edit[key], 2000) for key in ("before", "after")} if edit else None
    edit_size = sum(units(value) for value in excerpt.values()) if excerpt else 0
    return {
        "instruction": instruction,
        "response": clip(response, 12000 - units(instruction) - edit_size),
        "outcome": outcome,
        **({"edit": excerpt} if excerpt else {}),
    }


def proposal_edit(proposal):
    # Only exact text replacements have comparable before/after excerpts.
    # Do not flatten structural, formatting or math operations into fake text.
    operations = proposal.get("operations", []) if proposal else []
    if len(operations) != 1:
        return None
    operation = operations[0]
    if operation.get("type") not in ("replace_text", "replace_selection", "replace_block_range"):
        return None
    before = operation.get("target", {}).get("expectedText")
    after = operation.get("value")
    if not isinstance(before, str) or not isinstance(after, str):
        return None
    return {"before": before, "after": after}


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
