"""Bundled structural contracts plus native relational/security validation.

Public AI wire schemas are copied from the repository contracts directory at build
time. Service-internal schemas live alongside them. No JavaScript runtime is needed.
"""

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError, validators

from lunar_ai.common.studio.errors import ServiceError
from lunar_ai.common.studio.text import units
from lunar_ai.schemas.studio.node_operations import validate_content


def _length(keyword, compare):
    def check(_validator, limit, instance, _schema):
        if isinstance(instance, str) and compare(units(instance), limit):
            yield ValidationError(f"String violates {keyword}={limit} UTF-16 code units")

    return check


WireValidator = validators.extend(
    Draft202012Validator,
    {
        "maxLength": _length("maxLength", lambda size, limit: size > limit),
        "minLength": _length("minLength", lambda size, limit: size < limit),
    },
)


@lru_cache(maxsize=32)
def schema(name: str) -> dict:
    return json.loads((Path(__file__).with_name("contracts") / f"{name}.json").read_text("utf-8"))


def _resolve(shape, root):
    if "$ref" in shape:
        target = root
        for key in shape["$ref"].removeprefix("#/").split("/"):
            target = target[key.replace("~1", "/").replace("~0", "~")]
        return target
    return shape


def _normalize(value, shape, root):
    shape = _resolve(shape, root)
    for branches in (shape.get("anyOf"), shape.get("oneOf")):
        if branches:
            if isinstance(value, dict):
                for branch in branches:
                    candidate = _resolve(branch, root)
                    props = candidate.get("properties", {})
                    constants = {
                        key: prop["const"] for key, prop in props.items() if "const" in prop
                    }
                    if constants and all(
                        value.get(key) == expected for key, expected in constants.items()
                    ):
                        return _normalize(value, candidate, root)
            return value
    if isinstance(value, str) and shape.get("x-trim"):
        return value.strip(
            "\ufeff \t\n\r\v\f\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005"
            "\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
        )
    if isinstance(value, dict):
        for key, child in shape.get("properties", {}).items():
            if key not in value and "default" in child:
                value[key] = deepcopy(child["default"])
            if key in value:
                value[key] = _normalize(value[key], child, root)
    elif isinstance(value, list) and "items" in shape:
        value = [_normalize(item, shape["items"], root) for item in value]
    return value


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _relations(value):
    if isinstance(value, list):
        for item in value:
            _relations(item)
        return
    if not isinstance(value, dict):
        return
    if {"sourceKey", "from", "to", "expectedText"} <= value.keys():
        require(value["to"] >= value["from"], "Reversed target range")
        require(
            units(value["expectedText"]) == value["to"] - value["from"], "Target text length drift"
        )
    if "expectedDisplay" in value:
        require(
            value["expectedTagName"] == ("span" if value["expectedDisplay"] == "inline" else "p"),
            "Math tag/display mismatch",
        )
    if "candidateId" in value and "target" in value:
        target = value["target"]
        if "text" in value and "expectedText" in target:
            require(target["expectedText"] == value["text"], "Candidate text drift")
        if "latex" in value:
            require(
                target["expectedLatex"] == value["latex"]
                and target["expectedDisplay"] == value["display"],
                "Math candidate drift",
            )
    for key in ("addTags", "removeTags", "allowedOperations", "sourceUnitKeys"):
        if key in value:
            require(len(set(value[key])) == len(value[key]), f"Duplicate {key}")
    if "addTags" in value:
        add, remove = set(value["addTags"]), set(value["removeTags"])
        require(bool(add or remove) and not add.intersection(remove), "Invalid format tags")
        require(not {"sup", "sub"} <= add, "Superscript and subscript conflict")
    if "operations" in value:
        operations = value["operations"]
        exclusive = {
            "replace_selection",
            "wrap_selection",
            "replace_block_range",
            "insert_math",
            "upsert_summary",
            "edit_node",
        }
        require(
            not any(op["type"] in exclusive for op in operations) or len(operations) == 1,
            "Operation must be the proposal's only operation",
        )
        if any(op["type"] == "format_selection" for op in operations):
            require(
                all(op["type"] == "format_selection" for op in operations), "Mixed formatting batch"
            )
            _no_overlaps(operations)
    operation = value.get("type")
    if operation == "edit_node" or value.get("kind") == "edit_node":
        if "content" in value:
            validate_content(value["content"])
    if "nodeCandidates" in value:
        candidates = value["nodeCandidates"]
        require(len({c["candidateId"] for c in candidates}) == len(candidates), "Duplicate node ID")
        require(
            len({c["target"]["sourceKey"] for c in candidates}) == len(candidates),
            "Duplicate node target",
        )
        require(sum(c["selected"] for c in candidates) <= 1, "Multiple selected nodes")
        seen = set()
        previous = 0
        for candidate in candidates:
            require(candidate["order"] > previous, "Unordered node catalog")
            require(
                not candidate.get("parentId") or candidate["parentId"] in seen,
                "Invalid node parent",
            )
            require(
                candidate["tagName"] == candidate["target"]["expectedTagName"], "Node tag drift"
            )
            previous = candidate["order"]
            seen.add(candidate["candidateId"])
    if operation in ("format_selection", "wrap_selection"):
        require(value["target"]["to"] > value["target"]["from"], "Empty format target")
    if operation == "replace_block_range":
        require(
            "\r" not in value["value"] and "\n" not in value["value"], "Multi-paragraph replacement"
        )
    if operation == "set_math_latex":
        require(value["value"] != value["target"]["expectedLatex"], "Unchanged math")
    if operation == "insert_math":
        require(bool(value["value"]), "Empty formula")
    if "blocks" in value and value.get("version") == "semantic-blocks/v1":
        seen = {}
        for block in value["blocks"]:
            require(block["blockId"] not in seen, "Duplicate block ID")
            require(not block.get("parentId") or block["parentId"] in seen, "Invalid block parent")
            require(
                all(
                    seen.get(key, {}).get("kind") == "heading"
                    for key in block.get("sectionPath", [])
                ),
                "Invalid section path",
            )
            if block["kind"] == "heading":
                require(
                    bool(block.get("text", "").strip()) and "level" in block, "Incomplete heading"
                )
            if block["kind"] == "math":
                require("display" in block and "latex" in block, "Incomplete formula block")
            seen[block["blockId"]] = block
    if "exchanges" in value:
        total = sum(
            units(e["instruction"])
            + units(e["response"])
            + units(e.get("edit", {}).get("before", ""))
            + units(e.get("edit", {}).get("after", ""))
            for e in value["exchanges"]
        )
        require(total <= 12000, "Conversation exceeds budget")
    if "selection" in value:
        _context_relations(value)
    if "summaryChunk" in value:
        require(
            value["summaryChunk"]["chunkIndex"] <= value["summaryChunk"]["totalChunks"],
            "Invalid summary chunk index",
        )
    if "requestMode" in value or "allowedOperations" in value:
        _request_mode(value)
    for child in value.values():
        _relations(child)


def _no_overlaps(operations):
    previous = {}
    for operation in sorted(
        operations,
        key=lambda op: (op["target"]["sourceKey"], op["target"]["from"], op["target"]["to"]),
    ):
        target = operation["target"]
        key = target["sourceKey"]
        if key in previous:
            require(target["from"] >= previous[key]["to"], "Overlapping targets")
        previous[key] = target


def _context_relations(context):
    for key in ("editCandidates", "mathEditCandidates"):
        candidates = context.get(key, [])
        require(
            len({c["candidateId"] for c in candidates}) == len(candidates), "Duplicate candidate ID"
        )
    require(
        not (context.get("mathEditCandidates") and context["selection"]["kind"] == "math"),
        "Selected math cannot have additional candidates",
    )
    intents = ("editCandidatesCompleteForLiteral", "editCandidatesCompleteForLiteralFormatting")
    require(not all(key in context for key in intents), "Conflicting literal intents")
    for key in intents:
        if key in context:
            require(
                context.get("editCandidatesTruncated") is False and "editCandidates" in context,
                "Literal-complete candidates require a complete list",
            )
    parts = context.get("documentSummaryParts", [])
    for index, part in enumerate(parts, 1):
        require(
            part["chunkIndex"] == index and part["totalChunks"] == len(parts),
            "Incomplete summary parts",
        )
    budget = context.get("budget")
    if budget:
        total = sum(
            units(c["text"]) + units(c.get("blockText", ""))
            for c in context.get("editCandidates", [])
        )
        total += sum(
            units(b.get("text", "")) + units(b.get("latex", ""))
            for b in context.get("documentStructure", {}).get("blocks", [])
        )
        total += sum(units(p["overview"]) + sum(map(units, p["keyPoints"])) for p in parts)
        require(
            total <= budget["usedContentCharacters"] <= budget["maxContentCharacters"],
            "Inconsistent context budget",
        )


def _request_mode(request):
    mode, context = request.get("requestMode", "edit"), request["context"]
    if mode == "summary-chunk":
        structure = context.get("documentStructure", {})
        require(
            "summaryChunk" in request
            and context["selection"]["kind"] == "none"
            and bool(structure.get("blocks"))
            and not structure.get("truncated")
            and "documentSummaryParts" not in context
            and "upsert_summary" in request["allowedOperations"],
            "Invalid summary chunk request",
        )
    elif mode == "summary-reduce":
        require(
            "summaryChunk" not in request
            and context["selection"]["kind"] == "none"
            and bool(context.get("documentSummaryParts"))
            and "documentStructure" not in context
            and "upsert_summary" in request["allowedOperations"],
            "Invalid summary reduce request",
        )
    else:
        require(
            "summaryChunk" not in request and "documentSummaryParts" not in context,
            "Staging fields require a summary mode",
        )


def validate(name: str, value, *, status=400, code="invalid-request"):
    try:
        shape = schema(name)
        result = _normalize(deepcopy(value), shape, shape)
        WireValidator(shape).validate(result)
        if name in {
            "edit_request",
            "provider_result",
            "proposal",
            "edit_response",
            "model_output",
            "node_operation",
        }:
            _relations(result)
        if name == "validation_request":
            require(
                len({r["id"] for r in result["skill"]["rules"]}) == len(result["skill"]["rules"]),
                "Duplicate rule",
            )
            require(
                len({i["amendmentId"] for i in result["items"]}) == len(result["items"]),
                "Duplicate amendment",
            )
        return result
    except (ValidationError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise ServiceError(
            status, code, "The request or model result violates the protocol."
        ) from exc


def transport_response(request, provider_value):
    result = validate(
        "provider_result", provider_value, status=502, code="invalid-provider-response"
    )
    if result["kind"] == "proposal":
        proposal = result["proposal"]
        for valid, code in (
            (proposal["requestId"] == request["requestId"], "request-mismatch"),
            (proposal["baseVersion"] == request["baseVersion"], "version-mismatch"),
            (
                all(op["type"] in request["allowedOperations"] for op in proposal["operations"]),
                "operation-not-allowed",
            ),
        ):
            if not valid:
                raise ServiceError(
                    502, code, "Provider proposal does not match the active request."
                )
    return validate(
        "edit_response",
        {
            **result,
            "protocolVersion": "lunar-ai-edit/v1",
            "offsetUnit": "utf16-code-unit",
            "requestId": request["requestId"],
        },
        status=502,
        code="invalid-provider-response",
    )
