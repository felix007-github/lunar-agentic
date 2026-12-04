"""Project Search journal records onto metadata-only execution events."""

from lunar_api.common.execution_log import log_event


def search_event(event, request_id, conversation_id=None, *, run_id=None, **fields):
    log_event(
        "legal-search",
        event,
        requestId=request_id,
        conversationId=conversation_id,
        runId=run_id,
        **fields,
    )


def log_result(result, *, conversation_id=None, run_id=None, status):
    correlation = {
        "request_id": result["id"],
        "conversation_id": conversation_id,
        "run_id": run_id,
    }
    for step in result.get("trace") or ():
        kind = step.get("kind")
        status_name = step.get("status")
        output = step.get("output")
        metadata = {}
        if kind in ("resolve_attachment", "read_attachment") and isinstance(output, dict):
            metadata = {
                "documentId": output.get("id"),
                "documentRevision": output.get("revision"),
                "blockIds": output.get("blockIds"),
            }
        search_event(
            "step.finished",
            **correlation,
            step=kind,
            status={"success": "completed", "error": "failed"}.get(status_name, status_name),
            durationMs=step.get("durationMs"),
            **metadata,
        )
    error_code = {
        "failed": "execution-failed", "cancelled": "request-cancelled"
    }.get(status)
    search_event(
        "request.finished",
        **correlation,
        status=status,
        resultKind=result.get("kind"),
        modelCalls=result.get("calls"),
        sourceCount=len(result.get("sources") or ()),
        errorCode=error_code,
    )
