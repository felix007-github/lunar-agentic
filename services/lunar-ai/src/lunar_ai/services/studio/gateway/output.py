import json
import re

from lunar_ai.common.studio.errors import ServiceError
from lunar_ai.common.studio.text import clip
from lunar_ai.schemas.studio.contracts import validate
from lunar_ai.services.studio.gateway.prompts import selected_text


def invalid_output():
    return ServiceError(
        502, "invalid-provider-response", "The AI model returned an invalid result."
    )


def unfence(value):
    match = re.fullmatch(r"```(?:json)?\s*([\s\S]*?)\s*```", value.strip(), re.I)
    return match[1] if match else value.strip()


def parse_output(value, *, plain=False):
    value = unfence(value)
    try:
        parsed = json.loads(value)
    except (ValueError, RecursionError) as exc:
        if not plain or value.startswith(("{", "[")):
            raise invalid_output() from exc
        parsed = value
    try:
        return validate("model_output", parsed, status=502, code="invalid-provider-response")
    except ServiceError:
        text = (
            parsed
            if isinstance(parsed, str)
            else parsed.get("message")
            if isinstance(parsed, dict) and parsed.get("kind", "message") == "message"
            else None
        )
        if plain and isinstance(text, str):
            text = clip(text.replace("\0", "").strip(), 100000).strip()
            if text:
                return {"kind": "message", "message": text}
        raise invalid_output() from None


def parse_scope(value):
    try:
        result = json.loads(unfence(value))
        if (
            isinstance(result, dict)
            and set(result) == {"kind", "message"}
            and result["kind"] == "message"
        ):
            return validate("model_output", result, status=502, code="invalid-provider-response")
        if (
            isinstance(result, dict)
            and set(result) == {"scope", "summary"}
            and result["scope"] in ("selection", "document")
            and isinstance(result["summary"], str)
            and result["summary"].strip()
        ):
            return validate(
                "provider_result",
                {"kind": "scope-resolution", **result},
                status=502,
                code="invalid-provider-response",
            )
    except (ValueError, TypeError, RecursionError):
        pass
    raise invalid_output()


def summary_han(value):
    return (
        re.search(
            r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]",
            "\n".join([value["overview"], *value["keyPoints"]]),
        )
        is not None
    )


def staged_summary(value):
    def bounded(value, size):
        return clip(value.strip(), size).strip() if isinstance(value, str) else ""

    unwrapped = unfence(value)
    candidates = [unwrapped]
    start, end = unwrapped.find("{"), unwrapped.rfind("}")
    if end > start >= 0:
        candidates.append(unwrapped[start : end + 1])
    for candidate in candidates:
        try:
            root = json.loads(candidate)
        except (ValueError, RecursionError):
            continue
        if not isinstance(root, dict):
            continue
        for item in (
            root,
            root.get("documentSummary"),
            root.get("document_summary"),
            root.get("result"),
        ):
            if (
                not isinstance(item, dict)
                or item.get("kind", "document_summary") != "document_summary"
            ):
                continue
            points = item.get("keyPoints", item.get("key_points"))
            overview = bounded(item.get("overview"), 4000)
            if overview and isinstance(points, list):
                points = [text for point in points if (text := bounded(point, 1000))][:12]
                if points:
                    return {
                        "kind": "document_summary",
                        "title": bounded(item.get("title"), 200) or "Content Summary",
                        "overview": overview,
                        "keyPoints": points,
                        "summary": bounded(item.get("summary"), 10000)
                        or "Generate or update the document summary",
                    }
    lines = [
        line.strip()
        for line in re.sub(
            r"^```(?:json|markdown)?\s*|\s*```$", "", value.strip(), flags=re.I
        ).splitlines()
        if line.strip()
    ]
    points = [
        bounded(match[1], 1000)
        for line in lines
        if (match := re.match(r"^(?:[-*•]|\d+[.)])\s+(.+)$", line))
    ][:12]
    if not points:
        raise invalid_output()
    overview = " ".join(
        re.sub(r"^overview\s*:\s*", "", line, flags=re.I)
        for line in lines
        if not re.match(r"^(?:[-*•]|\d+[.)]|#{1,6})\s+", line)
        and not re.fullmatch(r"(?:content\s+summary|key\s+points?)\s*:?", line, re.I)
    )
    return {
        "kind": "document_summary",
        "title": "Content Summary",
        "overview": bounded(overview, 4000) or points[0],
        "keyPoints": points,
        "summary": "Generate or update the document summary",
    }


def normalize_formatting(request, result):
    if (
        result["kind"] != "replace_selection"
        or request["context"]["selection"]["kind"] != "text"
        or not re.search(
            r"\b(?:bold\w*|italic\w*|underline\w*|strikethrough|strike[- ]?through|"
            r"highlight\w*|inline code|superscript|subscript)\b|"
            r"加粗|粗体|斜体|下划线|删除线|高亮|行内代码|上标|下标",
            request["instruction"],
            re.I,
        )
        or re.search(
            r"\b(?:literal(?:ly)?|verbatim|asterisks?|markdown\s+(?:markers?|syntax))\b|字面|原样|星号|Markdown\s*(?:标记|语法)",
            request["instruction"],
            re.I,
        )
    ):
        return result
    inner, selected, tags = result["replacementText"], selected_text(request), []
    wrappers = [
        ("**", "b"),
        ("__", "b"),
        ("~~", "s"),
        ("==", "mark"),
        ("`", "code"),
        ("*", "i"),
        ("_", "i"),
    ]
    while inner != selected:
        wrapper = next(
            (
                (text, tag)
                for text, tag in wrappers
                if inner.startswith(text) and inner.endswith(text) and len(inner) >= len(text) * 2
            ),
            None,
        )
        if wrapper:
            tags.append(wrapper[1])
            inner = inner[len(wrapper[0]) : -len(wrapper[0])]
            continue
        html = re.fullmatch(
            r"<(b|strong|i|em|u|s|strike|mark|code|sup|sub)>([\s\S]*)</\1>", inner, re.I
        )
        if html:
            tag = html[1].lower()
            tags.append({"strong": "b", "em": "i", "strike": "s"}.get(tag, tag))
            inner = html[2]
        else:
            break
    if inner == selected and tags and not {"sup", "sub"} <= set(tags):
        return {
            "kind": "format_selection",
            "addTags": list(dict.fromkeys(tags)),
            "removeTags": [],
            "summary": result["summary"],
        }
    if (
        tags
        or re.search(r"</?[A-Za-z][^>]*>", result["replacementText"])
        or any(
            result["replacementText"].startswith(text)
            and result["replacementText"].endswith(text)
            and len(result["replacementText"]) >= 2 * len(text)
            for text, _ in wrappers
        )
    ):
        return {"kind": "message", "message": "模型未返回可安全应用的选区格式变更，请重试。"}
    return result


def no_op(request, result):
    kind, context = result["kind"], request["context"]
    if kind == "replace_selection":
        return context["selection"]["kind"] in (
            "text",
            "multi_text",
            "multi_block_text",
        ) and result["replacementText"] == selected_text(request)
    if kind == "replace_all_text":
        return result["matchText"] == result["replacementText"]
    if kind == "set_math_latex":
        return (
            context["selection"]["kind"] == "math"
            and result["latex"] == context["selection"]["target"]["expectedLatex"]
        )
    if kind in ("replace_candidate", "set_math_candidate"):
        text = kind == "replace_candidate"
        candidate = next(
            (
                c
                for c in context.get("editCandidates" if text else "mathEditCandidates", [])
                if c["candidateId"] == result["candidateId"]
            ),
            None,
        )
        return (
            candidate is not None
            and candidate["text" if text else "latex"]
            == result["replacementText" if text else "latex"]
        )
    if kind == "edit_batch":
        return any(no_op(request, edit) for edit in result["edits"])
    return False
