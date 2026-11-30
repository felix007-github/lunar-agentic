"""Project saved legal executions for the read-only task viewer."""

import copy
import hashlib
import json


def encoded(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def preview(value, limit):
    raw = encoded(value)
    if len(raw) <= limit:
        return copy.deepcopy(value)
    return {
        "truncated": True,
        "originalBytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "preview": raw[:limit].decode("utf-8", errors="ignore"),
    }


def legal_snapshot(result, review_id, observed_at):
    created = result.get("createdAt") or observed_at
    status = (
        "cancelled"
        if result.get("cancelled")
        else "failed"
        if result.get("kind") == "error"
        else "completed"
    )
    original = result.get("execution")
    execution = (
        {
            "engine": original["engine"],
            "workflow": original["graph"],
            "version": original["version"],
        }
        if original
        else {
            "engine": "legal-search-chat",
            "workflow": "legal-search/chat-v1",
            "version": result.get("runtimeVersion") or "unversioned",
        }
    )
    steps = []
    for step in result.get("trace", []):
        item = {
            "id": step["id"],
            "kind": step["kind"],
            "name": step["name"],
            "status": {"success": "completed", "error": "failed", "skipped": "skipped"}[
                step["status"]
            ],
            "input": copy.deepcopy(step.get("input")),
            "output": copy.deepcopy(step.get("output")),
        }
        if step.get("durationMs") is not None:
            item["durationMs"] = step["durationMs"]
        steps.append(item)
    conversation = result.get("conversationId")
    snapshot = {
        "schemaVersion": "agent-run/v1",
        "id": result["id"],
        "application": "legal-search",
        "kind": "legal-search." + result.get("kind", "search"),
        "title": result["task"]["title"][:1000],
        "subject": {"type": "conversation", "id": conversation or "history:" + result["id"]},
        "correlation": {
            "requestIds": [result["id"]],
            **({"conversationId": conversation} if conversation else {}),
        },
        "status": status,
        "revision": 1,
        "createdAt": created,
        "updatedAt": observed_at,
        "execution": execution,
        "steps": steps,
        "artifacts": [
            {
                "id": "answer",
                "kind": "answer",
                "status": "recorded",
                "preview": copy.deepcopy(result["summary"]),
                "metadata": {
                    "reviewId": review_id,
                    "skillId": result["skillId"],
                    "executionKind": result.get("executionKind", "public"),
                },
            }
        ],
        "events": [
            {
                "id": "observed",
                "sequence": 1,
                "type": "legal.result.observed",
                "occurredAt": observed_at,
                "data": {"reviewId": review_id, "sourceStatus": status},
            }
        ],
    }
    if status in ("failed", "cancelled"):
        snapshot["error"] = result["text"][:10000]
    # Full legal evidence remains in the source execution journal. Generic
    # observation uses bounded previews and never expands the intake payload.
    for limit in (16000, 8000, 4000, 2000, 1000, 0):
        for step, original_step in zip(snapshot["steps"], result.get("trace", []), strict=True):
            step["input"] = preview(original_step.get("input"), limit)
            step["output"] = preview(original_step.get("output"), limit)
        snapshot["artifacts"][0]["preview"] = preview(result["summary"], limit)
        if len(encoded(snapshot)) <= 400000:
            return snapshot
    # Identifiers and names are already bounded by the legal review contract.
    raise ValueError("Legal observation metadata exceeds the agent-run snapshot budget")
