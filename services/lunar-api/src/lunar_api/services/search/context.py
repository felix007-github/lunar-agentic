"""Build a bounded model context from the saved conversation."""

import re

HISTORY_LIMIT = 24_000
HISTORY_MESSAGES = 12
MEMORY_BATCH = 8
MEMORY_BUDGET = 12_000


def context_for(chat):
    history = []
    size = 0
    for item in reversed(completed_history(chat)[-HISTORY_MESSAGES:]):
        size += len(item["content"])
        if size > HISTORY_LIMIT:
            break
        history.append({"role": item["role"], "content": item["content"]})
    return list(reversed(history))


def completed_history(chat):
    return [item for item in chat["messages"][:-2] if item.get("status") == "complete"]


def terms(text):
    tokens = set()
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.lower()):
        if word.isascii():
            if len(word) > 1:
                tokens.add(word)
        else:
            tokens.update(word[index : index + 2] for index in range(len(word) - 1))
    return tokens


def conversation_memory(chat, message, history):
    """Keep original user wording and recall relevant earlier turns by source ID."""
    completed = completed_history(chat)
    older = completed[: len(completed) - len(history)]
    state = chat.get("memory") or {}
    remembered = set(state.get("messageIds", ()))
    archived = {item["id"]: item for item in older if item.get("id")}
    order = {identifier: index for index, identifier in enumerate(archived)}
    cursor = next(
        (
            index
            for index, item in enumerate(older)
            if item.get("id") == state.get("throughMessageId")
        ),
        -1,
    )
    eligible = [
        item
        for item in older[cursor + 1 :]
        if item.get("id") and item["role"] == "user" and item.get("kind") != "citation_upload"
    ]
    candidates = []
    size = 0
    for item in eligible[:MEMORY_BATCH]:
        size += len(item["content"])
        if size > MEMORY_BUDGET:
            break
        candidates.append({"id": item["id"], "content": item["content"]})

    query = terms(message)
    matches = (
        {identifier: len(query & terms(item["content"])) for identifier, item in archived.items()}
        if query
        else {}
    )
    important = sorted(
        (key for key in archived if key in remembered),
        key=lambda key: (matches.get(key, 0), order[key]),
        reverse=True,
    )
    relevant = [
        key
        for key in sorted(matches, key=matches.get, reverse=True)
        if matches[key] >= 2 and key not in remembered
    ][:4]
    context = {}
    for label, identifiers in (("remembered", important), ("earlierMessages", relevant)):
        selected = []
        size = 0
        for identifier in identifiers:
            item = archived[identifier]
            if size + len(item["content"]) > MEMORY_BUDGET // (
                2 if label == "earlierMessages" else 1
            ):
                continue
            selected.append({"id": identifier, "role": item["role"], "content": item["content"]})
            size += len(item["content"])
        if selected:
            context[label] = sorted(selected, key=lambda item: order[item["id"]])
    if candidates:
        context["memoryCandidates"] = candidates
    return context


def advance_memory(chat, candidates, selected):
    if not candidates or not isinstance(selected, list):
        return None
    identifiers = {item["id"] for item in candidates}
    if any(not isinstance(item, str) or item not in identifiers for item in selected):
        return None
    state = chat.get("memory") or {}
    return {
        "throughMessageId": candidates[-1]["id"],
        "messageIds": list(dict.fromkeys([*state.get("messageIds", ()), *selected])),
    }
