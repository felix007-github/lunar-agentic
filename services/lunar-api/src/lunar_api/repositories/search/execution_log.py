"""Project Search journal records onto metadata-only execution events."""

from time import perf_counter, time_ns

from lunar_api.common.execution_log import log_event

_RETRIEVAL_MODES = frozenset({"lexical", "hybrid", "pageindex"})
_LOOKUP_MODES = {
    "library_contract": "contract-lookup",
    "library_lookup": "catalog-lookup",
    "read_attachment": "document-read",
    "read_material": "document-read",
}
_FALLBACK_REASONS = frozenset(
    {
        "pageindex_no_verified_answer",
        "vector-no-indexable-content",
        "vector-index-pending",
        "vector-index-deferred",
        "vector-index-build-failed",
        "vector-embedding-failed",
        "vector-embedding-timeout",
        "vector-search-failed",
        "vector-search-timeout",
        "vector-search-no-matches",
    }
)


def _safe_fallback_reason(value):
    if isinstance(value, str) and value:
        return value if value in _FALLBACK_REASONS else "other"
    return None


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
    retrieval = result.get("retrieval") or {}
    lookup_mode = None
    for step in result.get("trace") or ():
        kind = step.get("kind")
        status_name = step.get("status")
        output = step.get("output")
        metadata = {}
        if kind in (
            "resolve_attachment",
            "read_attachment",
            "resolve_material",
            "read_material",
        ) and isinstance(output, dict):
            metadata = {
                "documentId": output.get("id"),
                "documentRevision": output.get("revision"),
                "blockIds": output.get("blockIds"),
            }
        if status_name == "success" and isinstance(output, dict):
            if kind == "library_qa" and not retrieval:
                # A later model or commit error can leave the mode only in the completed step.
                retrieval = output.get("retrieval") or {}
            elif kind != "read_material" or output.get("revision") is not None:
                lookup_mode = _LOOKUP_MODES.get(kind, lookup_mode)
        search_event(
            "step.finished",
            **correlation,
            step=kind,
            status={"success": "completed", "error": "failed"}.get(status_name, status_name),
            durationMs=step.get("durationMs"),
            **metadata,
        )
    error_code = {"failed": "execution-failed", "cancelled": "request-cancelled"}.get(status)
    mode = retrieval.get("mode") if isinstance(retrieval, dict) else None
    retrieval_metadata = {"retrievalMode": lookup_mode}
    if isinstance(mode, str) and mode in _RETRIEVAL_MODES:
        retrieval_metadata.update(
            retrievalMode=mode,
            vectorCoverage="partial"
            if mode == "hybrid" and retrieval.get("vectorCoverage") == "partial"
            else None,
            fallbackReason=_safe_fallback_reason(retrieval.get("fallbackReason")),
            vectorFallbackReason=_safe_fallback_reason(retrieval.get("vectorFallbackReason")),
        )
    search_event(
        "request.finished",
        **correlation,
        status=status,
        resultKind=result.get("kind"),
        modelCalls=result.get("calls"),
        sourceCount=len(result.get("sources") or ()),
        errorCode=error_code,
        **retrieval_metadata,
    )
