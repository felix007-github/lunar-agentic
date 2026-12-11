import uuid
from copy import deepcopy

from lunar_ai.common.studio.text import units
from lunar_ai.services.studio.gateway.prompts import selected_text


def message(text):
    return {"kind": "message", "message": text}


def operation(kind, target=None, **values):
    return {
        "operationId": "operation-" + str(uuid.uuid4()),
        "type": kind,
        **({"target": deepcopy(target)} if target is not None else {}),
        **values,
    }


def proposal(request, result, operations):
    return {
        "kind": "proposal",
        "proposal": {
            "protocolVersion": request["protocolVersion"],
            "offsetUnit": request["offsetUnit"],
            "requestId": request["requestId"],
            "proposalId": "proposal-" + str(uuid.uuid4()),
            "baseVersion": deepcopy(request["baseVersion"]),
            "summary": result["summary"],
            "operations": operations,
        },
    }


def summary_proposal(request, result):
    return proposal(
        request,
        result,
        [
            operation(
                "upsert_summary",
                templateId="document-summary-v1",
                value={
                    "title": "Content Summary",
                    "overview": result["overview"],
                    "keyPoints": result["keyPoints"],
                },
            )
        ],
    )


def literal_matches(candidates, text, containing=False):
    matches, seen = [], set()
    for candidate in candidates:
        start = 0
        while start <= len(candidate["text"]) - len(text):
            position = candidate["text"].find(text, start)
            if position < 0:
                break
            target = deepcopy(candidate["target"])
            if not containing:
                target.update(
                    {
                        "from": target["from"] + units(candidate["text"][:position]),
                        "to": target["from"] + units(candidate["text"][:position]) + units(text),
                        "expectedText": text,
                    }
                )
            identity = (target["sourceKey"], target["from"], target["to"])
            if identity not in seen:
                seen.add(identity)
                matches.append(target)
                if len(matches) > 100:
                    return matches
            if containing:
                break
            start = position + len(text)
    return matches


def overlaps(targets):
    previous = {}
    for target in sorted(targets, key=lambda t: (t["sourceKey"], t["from"], t["to"])):
        key = target["sourceKey"]
        if key in previous and (
            target["from"] < previous[key]["to"]
            or (
                target["from"] == previous[key]["from"]
                and (target["from"] == target["to"] or previous[key]["from"] == previous[key]["to"])
            )
        ):
            return True
        previous[key] = target
    return False


def batch_operations(request, result):
    context = request["context"]
    selection = context["selection"]["kind"]
    if selection not in ("none", "node") or (
        selection == "node" and context.get("editCandidatesTruncated") is not False
    ):
        return message("当前选区或节点候选不完整，不能执行选区外的组合修改。")
    formats = any(edit["kind"] == "format_candidate" for edit in result["edits"])
    if formats and (
        any(edit["kind"] != "format_candidate" for edit in result["edits"])
        or "format_selection" not in request["allowedOperations"]
    ):
        return message("组合格式修改不能与文本替换或公式修改混在同一批中。")
    operations, seen = [], set()
    for edit in result["edits"]:
        math = edit["kind"] == "set_math_candidate"
        candidates = context.get("mathEditCandidates" if math else "editCandidates", [])
        candidate = next((c for c in candidates if c["candidateId"] == edit["candidateId"]), None)
        if candidate is None:
            return message("组合修改中的候选不存在或已失效，整批修改未生成。")
        target = candidate["target"]
        identity = (
            ("math", target["sourceKey"])
            if math
            else ("text", target["sourceKey"], target["from"], target["to"])
        )
        if identity in seen:
            return message("组合修改包含重复的目标，整批修改未生成。")
        seen.add(identity)
        if edit["kind"] == "format_candidate":
            operations.append(
                operation(
                    "format_selection",
                    target,
                    addTags=edit["addTags"],
                    removeTags=edit["removeTags"],
                )
            )
        else:
            value = edit["latex" if math else "replacementText"]
            if value == candidate["latex" if math else "text"]:
                return message("组合修改中有内容没有发生变化，整批修改未生成。")
            operations.append(
                operation("set_math_latex" if math else "replace_text", target, value=value)
            )
    if overlaps([op["target"] for op in operations if op["type"] != "set_math_latex"]):
        return message("组合修改包含重叠的文本目标，整批修改未生成。")
    return proposal(request, result, operations)


def resolve_operations(request, result):
    context, allowed = request["context"], request["allowedOperations"]
    selection, kind = context["selection"], result["kind"]
    selected = selection["kind"]
    candidates = context.get("editCandidates", [])
    if kind == "message":
        return result
    if kind == "edit_node":
        nodes = {node["candidateId"]: node for node in context.get("nodeCandidates", [])}
        if "edit_node" not in allowed or result["candidateId"] not in nodes:
            return message("当前请求没有提供对应的结构节点，未生成修改。")
        target = nodes[result["candidateId"]]
        values = {"action": result["action"]}
        if "content" in result:
            values["content"] = result["content"]
        if "destinationId" in result:
            destination = nodes.get(result["destinationId"])
            if not destination or destination is target:
                return message("移动目标不明确或与原节点相同，未生成修改。")
            values["destination"] = destination["target"]
        return proposal(request, result, [operation("edit_node", target["target"], **values)])
    if kind == "format_selection":
        if (
            selected != "text"
            or not selected_text(request)
            or not ({"format_selection", "wrap_selection"} & set(allowed))
        ):
            return message("当前选区不支持所请求的行内格式，请只选择同一文本节点中的非空文字。")
        if "format_selection" not in allowed:
            if len(result["addTags"]) != 1 or result["removeTags"]:
                return message("当前客户端仅支持旧版单一格式操作，请升级编辑器后重试。")
            return proposal(
                request,
                result,
                [operation("wrap_selection", selection["range"], tagName=result["addTags"][0])],
            )
        return proposal(
            request,
            result,
            [
                operation(
                    "format_selection",
                    selection["range"],
                    addTags=result["addTags"],
                    removeTags=result["removeTags"],
                )
            ],
        )
    complete = context.get("editCandidatesCompleteForLiteral")
    formatting = context.get("editCandidatesCompleteForLiteralFormatting")
    if complete is not None and (
        kind != "replace_all_text" or any(result[key] != complete[key] for key in complete)
    ):
        return message("模型返回的修改与已完成全文定位的原文不一致，未生成部分修改。")
    if formatting is not None and (
        kind != "format_all_text" or any(result[key] != formatting[key] for key in formatting)
    ):
        return message("模型返回的格式修改与已完成全文定位的目标不一致，未生成部分修改。")
    if kind == "document_summary":
        structure = context.get("documentStructure")
        complete = (
            bool(structure.get("blocks")) and not structure["truncated"]
            if structure is not None
            else bool(candidates) and context.get("editCandidatesTruncated") is False
        )
        if selected != "none" or "upsert_summary" not in allowed or not complete:
            return message("生成全文摘要需要完整、未裁剪的文档上下文，本次未生成部分摘要。")
        return summary_proposal(request, result)
    if kind == "insert_math":
        if selected != "text" or "insert_math" not in allowed:
            return message("当前选区不支持相对插入公式，请只选择同一文本节点中的一段文字。")
        return proposal(
            request,
            result,
            [
                operation(
                    "insert_math",
                    {
                        "anchor": selection["range"],
                        "placement": result["placement"],
                        "display": "inline",
                    },
                    value=result["latex"],
                )
            ],
        )
    if kind == "edit_batch":
        return batch_operations(request, result)
    if kind == "set_math_candidate":
        candidate = next(
            (
                c
                for c in context.get("mathEditCandidates", [])
                if c["candidateId"] == result["candidateId"]
            ),
            None,
        )
        if candidate is None or candidate["latex"] == result["latex"]:
            return message("公式候选不存在、已失效或 LaTeX 未变化，未生成修改。")
        return proposal(
            request,
            result,
            [operation("set_math_latex", candidate["target"], value=result["latex"])],
        )
    if selected == "math":
        if kind != "set_math_latex":
            return message("当前存在明确公式选区，模型不得修改公式之外的内容，未生成修改。")
        if result["latex"] == selection["target"]["expectedLatex"]:
            return message("模型返回的公式与当前 LaTeX 相同，没有可预览的修改。")
        return proposal(
            request,
            result,
            [operation("set_math_latex", selection["target"], value=result["latex"])],
        )
    if selected == "none" and kind in ("replace_all_text", "format_all_text"):
        formatting_action = kind == "format_all_text"
        if request.get("contextScope") != "full-document":
            return message("全文候选不完整，无法保证修改所有匹配内容，未生成部分修改。")
        if formatting_action and "format_selection" not in allowed:
            return message("当前客户端不支持全文批量格式修改，请升级编辑器后重试。")
        if not formatting_action and result["replacementText"] == result["matchText"]:
            return message("批量替换的新旧内容相同，没有可预览的修改。")
        containing = formatting_action and result["targetScope"] == "containing-blocks"
        if context.get("editCandidatesTruncated") is not False or (
            containing and formatting is None
        ):
            return {
                "kind": "literal-format-resolution" if formatting_action else "literal-resolution",
                **{key: result[key] for key in ("matchText", "summary")},
                **(
                    {key: result[key] for key in ("targetScope", "addTags", "removeTags")}
                    if formatting_action
                    else {"replacementText": result["replacementText"]}
                ),
            }
        targets = (
            [deepcopy(c["target"]) for c in candidates]
            if containing
            else literal_matches(candidates, result["matchText"])
        )
        if not targets:
            return message("全文可编辑内容中没有找到精确文本或包含该文本的段落。")
        if len(targets) > 100:
            return message("全文匹配超过 100 处，请缩小范围或拆分指令。")
        if overlaps(targets):
            return message("全文候选包含重叠的文本范围，无法安全生成批量修改。")
        values = (
            {"addTags": result["addTags"], "removeTags": result["removeTags"]}
            if formatting_action
            else {"value": result["replacementText"]}
        )
        return proposal(
            request,
            result,
            [
                operation(
                    "format_selection" if formatting_action else "replace_text", target, **values
                )
                for target in targets
            ],
        )
    if selected in ("none", "node"):
        if selected == "node" and context.get("editCandidatesTruncated") is not False:
            return message("所选节点的可编辑子节点不完整，未生成部分修改。")
        candidate = next(
            (c for c in candidates if c["candidateId"] == result.get("candidateId")), None
        )
        if kind != "replace_candidate" or candidate is None:
            return message("模型没有返回一个有效的明确文本候选，未生成修改。")
        if result["replacementText"] == candidate["text"]:
            return message("模型返回的内容与目标内容相同，没有可预览的修改。")
        return proposal(
            request,
            result,
            [operation("replace_text", candidate["target"], value=result["replacementText"])],
        )
    if selected not in ("text", "multi_text", "multi_block_text") or kind != "replace_selection":
        return message("当前存在明确选区，模型不得改到选区之外，未生成修改。")
    if selected == "multi_block_text" and (
        "\r" in result["replacementText"] or "\n" in result["replacementText"]
    ):
        return message("当前跨段落编辑只支持合并成一个段落，模型返回内容包含换行，未生成修改。")
    if result["replacementText"] == selected_text(request):
        return message("模型返回的内容与选中内容相同，没有可预览的修改。")
    target = selection["range"] if selected == "text" else selection["target"]
    operation_type = {
        "text": "replace_text",
        "multi_text": "replace_selection",
        "multi_block_text": "replace_block_range",
    }[selected]
    return proposal(
        request, result, [operation(operation_type, target, value=result["replacementText"])]
    )
