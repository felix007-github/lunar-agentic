"""Bounded, executable tool plans over a snapshot of current case memories."""
import copy
import re
import sqlite3
from time import monotonic

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evolution.summary import dates
from lunar_api.loop.memory.governance import status

FIELDS = {
    "delivery_date": {"label": "交付日期", "terms": ["交付日期", "交货日期", "交付时间", "交货时间"]},
    "dispute": {"label": "争议事项", "terms": ["争议事项", "争议", "对方主张", "异议"]},
}
TOOL_LABELS = {"retrieve_recent": "读取最近六条", "check_requirements": "检查所需信息",
               "search_missing": "检索缺失信息", "select_evidence": "筛选问题相关材料", "generate": "生成回答"}
BASE_WORKFLOW = {"version": 1, "steps": [
    {"id": "recent", "tool": "retrieve_recent", "limit": 6},
    {"id": "coverage", "tool": "check_requirements"},
    {"id": "answer", "tool": "generate"},
]}
MAX_SOURCES, MAX_STEPS, MAX_CONTEXT_CHARS = 8, 7, 16_000


def validate_workflow(value, candidate=False):
    if not isinstance(value, dict) or set(value) != {"version", "steps"} or type(value["version"]) is not int or value["version"] != 1:
        raise ServiceError(502, "工作流必须包含 version=1 与 steps。")
    steps = value["steps"]
    if not isinstance(steps, list) or not 2 <= len(steps) <= MAX_STEPS:
        raise ServiceError(502, "工作流需为 2—7 个受控步骤。")
    ids, checked, searched = set(), False, False
    for i, step in enumerate(steps):
        if not isinstance(step, dict) or set(step) - {"id", "tool", "limit", "when"}:
            raise ServiceError(502, "工作流步骤包含不支持的字段。")
        identifier, tool = step.get("id"), step.get("tool")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", identifier) or identifier in ids:
            raise ServiceError(502, "工作流步骤标识无效或重复。")
        ids.add(identifier)
        if not isinstance(tool, str) or tool not in TOOL_LABELS:
            raise ServiceError(502, "工作流引用了未注册的工具。")
        when = step.get("when", "always")
        if when not in ("always", "missing", "after_search"):
            raise ServiceError(502, "工作流条件不受支持。")
        if i == 0:
            if tool != "retrieve_recent" or step.get("limit") != 6 or type(step.get("limit")) is not int or when != "always":
                raise ServiceError(502, "首步保持读取最近六条，不能扩大初始窗口制造改善。")
        elif tool == "retrieve_recent":
            raise ServiceError(502, "初始读取只能执行一次。")
        if tool == "check_requirements":
            checked = True
        if tool == "search_missing":
            if not checked or searched or when != "missing" or type(step.get("limit")) is not int or not 1 <= step["limit"] <= 2:
                raise ServiceError(502, "补查只能在缺项检查后按条件执行一次，最多补充两条。")
            searched = True
        elif tool != "retrieve_recent" and "limit" in step:
            raise ServiceError(502, "该工具不接受数量参数。")
        if when == "after_search" and (not searched or tool not in ("check_requirements", "select_evidence")):
            raise ServiceError(502, "after_search 仅用于补查后的检查或筛选。")
        if tool == "generate" and (i != len(steps) - 1 or when != "always"):
            raise ServiceError(502, "生成工具必须在最后执行一次。")
    if steps[-1]["tool"] != "generate" or sum(s["tool"] == "generate" for s in steps) != 1 or not checked:
        raise ServiceError(502, "工作流必须检查信息并以一次生成结束。")
    if candidate and not searched:
        raise ServiceError(502, "本轮候选需包含受控补查分支。")
    return copy.deepcopy(value)


def requirements_for(question):
    requested = [field for field, spec in FIELDS.items() if any(term in question for term in spec["terms"])]
    return requested or list(FIELDS)


def fields_in(source):
    text, key = source["text"], source.get("key", "")
    result = []
    if dates(text) and ("delivery" in key or any(t in text for t in FIELDS["delivery_date"]["terms"])):
        result.append("delivery_date")
    if not any(t in text for t in ("尚未提供争议", "未说明争议")) and ("dispute" in key or any(t in text for t in FIELDS["dispute"]["terms"])):
        result.append("dispute")
    return result


def corpus_from_memories(memories, matter_id):
    rows = [m for m in memories if m.get("type") == "fact" and m.get("scope") == "matter"
            and m.get("matterId") == matter_id and status(m) == "active"]
    rows.sort(key=lambda m: (m.get("createdAt", ""), m["id"]))
    return [{"id": m["id"], "ref": f"S{i+1}", "text": m["lesson"], "key": m.get("key", ""),
             "assertionStatus": "user_reported"} for i, m in enumerate(rows)]


def coverage(sources, required):
    found = {field: [s["id"] for s in sources if field in fields_in(s)] for field in required}
    return {"found": found, "missing": [field for field, ids in found.items() if not ids]}


class CaseIndex:
    """Real SQLite FTS5 search; the index contains only this task's scoped snapshot."""
    def __init__(self, corpus):
        self.sources = {s["id"]: s for s in corpus}
        self.db = sqlite3.connect(":memory:")
        try:
            self.db.execute("CREATE VIRTUAL TABLE documents USING fts5(source_id UNINDEXED, content, tokenize='trigram')")
            self.db.executemany("INSERT INTO documents VALUES (?,?)", ((s["id"], s["text"] + " " + " ".join(
                FIELDS[f]["label"] for f in fields_in(s))) for s in corpus))
        except Exception:
            self.db.close()
            raise

    def search(self, field, excluded, limit):
        terms = [t for t in FIELDS[field]["terms"] if len(t) >= 3]
        query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        rows = self.db.execute("SELECT source_id,bm25(documents) FROM documents WHERE documents MATCH ? ORDER BY bm25(documents),rowid", (query,))
        hits = []
        for identifier, rank in rows:
            source = self.sources[identifier]
            if identifier not in excluded and field in fields_in(source):
                hits.append({"id": identifier, "ref": source["ref"], "rank": round(rank, 6)})
                if len(hits) == limit:
                    break
        return hits, {"field": field, "query": query, "engine": "SQLite FTS5 trigram", "hits": hits}

    def close(self):
        self.db.close()


def prepare_workflow(corpus, question, workflow=None):
    workflow = validate_workflow(workflow or BASE_WORKFLOW)
    if len(corpus) > 100 or len({s["id"] for s in corpus}) != len(corpus):
        raise ServiceError(400, "案件材料快照超过上限或存在重复标识。")
    required = requirements_for(question)
    focused = any(term in question for spec in FIELDS.values() for term in spec["terms"])
    selected, trace, searched, tool_calls = [], [], False, 0
    index = CaseIndex(corpus)
    try:
        for step in workflow["steps"]:
            started = monotonic()
            tool = step["tool"]
            before = coverage(selected, required)
            item = {"id": step["id"], "tool": tool, "label": TOOL_LABELS[tool], "when": step.get("when", "always")}
            skip = item["when"] == "missing" and not before["missing"] or item["when"] == "after_search" and not searched
            if skip:
                item.update(status="skipped", reason="信息已齐全，无需补查。" if not before["missing"] else "没有执行补查。")
            else:
                tool_calls += 1
                item["status"] = "done"
                if tool == "retrieve_recent":
                    selected = list(corpus[-6:])
                elif tool == "search_missing":
                    searched = True
                    queries, added = [], []
                    for field in before["missing"]:
                        remaining = min(step["limit"] - len(added), MAX_SOURCES - len(selected))
                        if remaining <= 0:
                            break
                        hits, query_trace = index.search(field, {s["id"] for s in selected}, remaining)
                        queries.append(query_trace)
                        for hit in hits:
                            source = index.sources[hit["id"]]
                            selected.append(source)
                            added.append(source["id"])
                    item.update(queries=queries, addedSourceIds=added,
                                reason="按缺失字段检索较早的生效材料。" if added else "当前案件中没有找到可补充的材料。")
                elif tool == "select_evidence":
                    relevant = [s for s in selected if set(fields_in(s)) & set(required)]
                    if relevant and focused:
                        item["removedSourceIds"] = [s["id"] for s in selected if s not in relevant]
                        selected = relevant
                elif tool == "generate":
                    item["status"] = "ready"
            item.update(sourceIds=[s["id"] for s in selected], refs=[s["ref"] for s in selected],
                        coverage=coverage(selected, required), elapsedMs=round((monotonic() - started) * 1000, 2))
            trace.append(item)
        if len(selected) > MAX_SOURCES or sum(len(s["text"]) for s in selected) > MAX_CONTEXT_CHARS:
            raise ServiceError(400, "工作流超过本轮材料或上下文预算。")
        final = coverage(selected, required)
        available = coverage(corpus, required)
        return {"sources": copy.deepcopy(selected), "requiredFields": required, "coverage": final,
                "focused": focused,
                "retrievableButMissing": [f for f in final["missing"] if available["found"][f]],
                "notProvided": [f for f in required if not available["found"][f]],
                "workflow": workflow, "workflowTrace": trace, "toolCalls": tool_calls,
                "sourceCount": len(corpus), "omitted": len(corpus) - len(selected)}
    finally:
        index.close()
