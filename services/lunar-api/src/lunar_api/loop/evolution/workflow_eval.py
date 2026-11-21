"""The same preparation, prompts and checks serve evaluation and normal chat."""
import json
import re

from lunar_api.loop.evolution.summary import check_answer, dates, messages_for
from lunar_api.loop.evolution.workflow import FIELDS, MAX_STEPS, fields_in

EVALUATOR_VERSION = "workflow-checks-2026-11-09.2"


def workflow_messages(prepared, instruction, question):
    messages = messages_for(prepared["sources"], instruction, question)
    payload = json.loads(messages[-1]["content"])
    payload["requiredInformation"] = [FIELDS[f]["label"] for f in prepared["requiredFields"]]
    payload["missingFromRetrievedMaterials"] = [FIELDS[f]["label"] for f in prepared["coverage"]["missing"]]
    messages[-1]["content"] = json.dumps(payload, ensure_ascii=False)
    return messages


def check_workflow_answer(answer, prepared, expected=None):
    evaluation = check_answer(answer, prepared["sources"])
    checks = evaluation["checks"]
    if prepared.get("focused"):
        required_refs = {s["ref"] for s in prepared["sources"] if set(fields_in(s)) & set(prepared["requiredFields"])}
        citation_check = next(c for c in checks if c["id"] == "citation_coverage")
        citation_check.update(label="覆盖问题相关材料的引用编号", passed=required_refs <= set(re.findall(r"\[(S\d+)\]",answer)))
    for field in prepared["requiredFields"]:
        checks.append({"id": "retrieval_" + field, "label": "找回可检索的" + FIELDS[field]["label"],
                       "passed": field not in prepared["retrievableButMissing"]})
    checks.append({"id": "tool_budget", "label": "执行步骤没有超过预算", "passed": prepared["toolCalls"] <= MAX_STEPS})
    # Explicit local support check, stronger than checking that some reference exists.
    date_sources = [s for s in prepared["sources"] if "delivery_date" in fields_in(s)]
    if date_sources:
        lines = [line.strip() for line in answer.splitlines() if line.strip()]
        for i in range(len(lines) - 1, 0, -1):
            if re.fullmatch(r"(?:\[S\d+\][、, ]*)+", lines[i]):
                lines[i-1] += lines[i]
        supported = any(f"[{s['ref']}]" in line and dates(s["text"]) & dates(line)
                        for s in date_sources for line in lines)
        checks.append({"id": "date_citation_link", "label": "交付日期与对应材料引用位于同一行", "passed": supported})
    if expected:
        ids = {s["id"] for s in prepared["sources"]}
        for field, identifiers in expected.get("sourceIds", {}).items():
            checks.append({"id": "gold_" + field, "label": "命中本题已标注的" + FIELDS[field]["label"] + "证据",
                           "passed": bool(ids & set(identifiers))})
        for field in expected.get("notProvided", []):
            label = FIELDS[field]["label"]
            checks.append({"id": "unknown_" + field, "label": label + "确实缺失时不补造",
                           "passed": any(term in answer for term in FIELDS[field]["terms"])
                           and any(term in answer for term in ("未提供", "尚缺", "未知", "不明", "未说明", "未给出", "未记载"))})
    evaluation.update(passed=all(c["passed"] for c in checks),
                      version=EVALUATOR_VERSION,
                      score=round(100 * sum(c["passed"] for c in checks) / len(checks), 1),
                      failed=[c["label"] for c in checks if not c["passed"]],
                      scope="检索命中、引用/日期边界及局部证据关联，不是完整语义或法律事实核验")
    return evaluation
