"""Project Search journal records onto metadata-only execution events."""

from time import perf_counter, time_ns

from lunar_api.common.execution_log import log_event


class ConversationCreateTiming:
    """Measure a new Search conversation without logging its payload or credentials."""

    def __init__(self):
        self.arrived_epoch_ms = time_ns() // 1_000_000
        self.marks = {"arrival": perf_counter()}
        self.conversation_id = None
        self.status_code = None

    def mark(self, phase):
        self.marks[phase] = perf_counter()

    def finish(self):
        self.mark("response_sent")
        segments = {
            "firstAuthMs": ("arrival", "first_auth"),
            "workspaceMs": ("first_auth", "workspace"),
            "reauthMs": ("workspace", "reauth"),
            "dispatchMs": ("reauth", "handler"),
            "storageQueueMs": ("handler", "storage_start"),
            "storageMs": ("storage_start", "storage_done"),
            "responseMs": ("storage_done", "response_sent"),
            "totalMs": ("arrival", "response_sent"),
        }
        search_event(
            "conversation.create.finished",
            None,
            self.conversation_id,
            statusCode=self.status_code,
            arrivedEpochMs=self.arrived_epoch_ms,
            responseEpochMs=time_ns() // 1_000_000,
            **{
                field: round((self.marks[end] - self.marks[start]) * 1000, 3)
                for field, (start, end) in segments.items()
                if start in self.marks and end in self.marks
            },
        )


def search_event(event, request_id, conversation_id=None, **fields):
    log_event(
        "legal-search",
        event,
        requestId=request_id,
        conversationId=conversation_id,
        **fields,
    )


def log_result(result, *, conversation_id=None, status):
    correlation = {
        "request_id": result["id"],
        "conversation_id": conversation_id,
    }
    for step in result.get("trace") or ():
        kind = step.get("kind")
        status_name = step.get("status")
        output = step.get("output")
        metadata = {}
        if kind in ("resolve_attachment", "read_attachment", "resolve_material", "read_material") and isinstance(output, dict):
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
