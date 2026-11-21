import json

from ...core.errors import ServiceError
from ...schemas.contracts import validate
from .operations import message, resolve_operations, summary_proposal
from .output import (
    invalid_output,
    no_op,
    normalize_formatting,
    parse_output,
    parse_scope,
    staged_summary,
    summary_han,
    unfence,
)
from .prompts import (
    consolidation_messages,
    model_messages,
    repair,
    scope_messages,
    selected_text,
    summary_messages,
    validation_messages,
)
from .stream_projection import MessageProjection


class GatewayProvider:
    id = "openai-compatible-gateway"

    def __init__(self, client):
        self.client = client

    async def streamed_complete(self, messages, emit, *, plain=True):
        projection = MessageProjection(plain)

        async def on_delta(chunk):
            delta = projection.push(chunk)
            if delta:
                await emit("message-delta", {"delta": delta})

        return await self.client.complete(messages, on_delta if emit else None)

    async def respond(self, request, emit=None):
        mode = request.get("requestMode", "edit")
        if mode == "scope-resolution":
            return parse_scope(
                await self.streamed_complete(scope_messages(request), emit, plain=False)
            )
        if mode in ("summary-chunk", "summary-reduce"):
            return await self.summary(request)
        context, selection = request["context"], request["context"]["selection"]["kind"]
        if (
            not selected_text(request)
            and selection not in ("none", "math")
            and not (selection == "node" and context.get("editCandidates"))
            and not context.get("mathEditCandidates")
            and not context.get("nodeCandidates")
        ):
            return message("当前选区不是可编辑文字，请重新选择文字或取消选区后使用智能全文定位。")
        if (
            selection == "none"
            and not any(
                (
                    context.get("editCandidates"),
                    context.get("nodeCandidates"),
                    context.get("mathEditCandidates"),
                    context.get("documentStructure", {}).get("blocks"),
                )
            )
            and request.get("requestMode") != "edit"
        ):
            return message("当前上下文没有可编辑的全文候选，请选择智能全文或先选中文字。")
        base = model_messages(request)
        result = normalize_formatting(
            request, parse_output(await self.streamed_complete(base, emit), plain=True)
        )
        if no_op(request, result):
            result = normalize_formatting(
                request,
                parse_output(
                    await self.client.complete(repair(base, result, "previous-output-is-no-op"))
                ),
            )
        if result["kind"] == "document_summary" and summary_han(result):
            result = normalize_formatting(
                request,
                parse_output(
                    await self.client.complete(repair(base, result, "summary-must-be-english"))
                ),
            )
            if result["kind"] != "document_summary" or summary_han(result):
                return message("模型没有返回符合要求的英文摘要，本次未生成修改。")
        return resolve_operations(request, result)

    async def summary(self, request):
        base = summary_messages(request)
        raw = await self.client.complete(base)
        try:
            result = staged_summary(raw)
        except ServiceError:
            repaired = await self.client.complete(
                repair(base, raw, "summary-output-must-match-json-contract")
            )
            try:
                result = staged_summary(repaired)
            except ServiceError:
                return message(
                    f"第 {request['summaryChunk']['chunkIndex']}/"
                    f"{request['summaryChunk']['totalChunks']} 个文档分块没有返回有效摘要，请重试。"
                    if request["requestMode"] == "summary-chunk"
                    else "最终摘要归并没有返回有效结果，请重试。"
                )
        if summary_han(result):
            repaired = await self.client.complete(repair(base, result, "summary-must-be-english"))
            try:
                result = staged_summary(repaired)
            except ServiceError:
                return message("模型没有返回符合要求的英文摘要，本次未生成修改。")
            if summary_han(result):
                return message("模型没有返回符合要求的英文摘要，本次未生成修改。")
        if request["requestMode"] == "summary-chunk":
            return {
                "kind": "summary-chunk",
                **request["summaryChunk"],
                "overview": result["overview"],
                "keyPoints": result["keyPoints"],
            }
        return summary_proposal(request, result)

    async def chat_consolidation(self, request):
        response = (await self.client.complete(consolidation_messages(request))).strip()
        if not response:
            raise invalid_output()
        return {
            "protocolVersion": "consolidation-chat/v1",
            "requestId": request["requestId"],
            "message": response,
        }

    async def validate_consolidation(self, request):
        try:
            result = validate(
                "validation_result",
                json.loads(unfence(await self.client.complete(validation_messages(request)))),
                status=502,
                code="invalid-provider-response",
            )
        except (ValueError, TypeError, RecursionError) as exc:
            raise invalid_output() from exc
        rules = {rule["id"] for rule in request["skill"]["rules"]}
        evidence = {item["amendmentId"]: item for item in request["items"]}
        seen = set()
        for item in result["results"]:
            identity = item["amendmentId"]
            if identity not in evidence or identity in seen:
                raise invalid_output()
            seen.add(identity)
            anchors = {marker["anchorId"] for marker in evidence[identity]["targetMarkers"]}
            returned = [check["ruleId"] for check in item["checks"]]
            if len(set(returned)) != len(returned) or set(returned) != rules:
                raise invalid_output()
            if any(
                not set(check.get("targetAnchorIds", [])) <= anchors for check in item["checks"]
            ):
                raise invalid_output()
        if seen != set(evidence):
            raise invalid_output()
        return {
            "protocolVersion": "document-validation/v1",
            "requestId": request["requestId"],
            **result,
        }


class UnconfiguredProvider:
    id = "unconfigured"

    async def respond(self, request, emit=None):
        raise ServiceError(503, "provider-unavailable", "No AI model provider is configured.")

    async def chat_consolidation(self, request):
        raise ServiceError(
            503,
            "consolidation-chat-provider-unavailable",
            "The configured AI provider does not support consolidation chat.",
        )

    async def validate_consolidation(self, request):
        raise ServiceError(
            503,
            "validation-provider-unavailable",
            "The configured AI provider does not support validation.",
        )
