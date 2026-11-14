import copy
import json
import sqlite3
from time import monotonic

from legal_search.core.protocol import ServiceError

LABELS = {"search_documents": "检索法律资料", "open_documents": "读取资料原文", "check_scope": "核对地区与年份", "compose_summary": "生成引用总结"}
BASE_SKILL = {"id": "legal-skill-v1", "name": "基础法律搜索", "reason": "初始流程仅按主题检索，未传递结构化地区与年份约束。", "steps": [
    {"tool": "search_documents", "bindConstraints": False, "limit": 2}, {"tool": "open_documents"}, {"tool": "compose_summary"}]}
TASKS = [
    {"id": "ny-delivery", "split": "development", "title": "纽约州 · 合同交付", "jurisdiction": "纽约州", "yearFrom": 2024, "topic": "合同 交付"},
    {"id": "nj-payment", "split": "holdout", "title": "新泽西州 · 合同付款", "jurisdiction": "新泽西州", "yearFrom": 2023, "topic": "合同 付款"},
    {"id": "ca-delivery", "split": "holdout", "title": "加州 · 现有流程已能命中", "jurisdiction": "加州", "yearFrom": 2021, "topic": "合同 交付"},
    {"id": "ma-empty", "split": "holdout", "title": "马萨诸塞州 · 没有符合条件的资料", "jurisdiction": "马萨诸塞州", "yearFrom": 2025, "topic": "合同 付款"},
]


def task_for(identifier):
    task = next((t for t in TASKS if t["id"] == identifier), None)
    if not task:
        raise ServiceError(400, "请选择页面提供的法律搜索任务。")
    return {**task, "question": f"请只检索{task['jurisdiction']}{task['yearFrom']}年及以后的{task['topic'].replace(' ', '')}争议资料，概括内容并给出引用；资料不足请说明。"}


def documents():
    rows = []
    for topic, word in (("delivery", "交付"), ("payment", "付款")):
        for index, state, year in ((1, "加州", 2021), (2, "加州", 2022), (3, "纽约州", 2025), (4, "纽约州", 2023), (5, "新泽西州", 2024)):
            # Equal keyword frequency makes the unconstrained baseline return the earlier CA rows.
            rows.append({"id": f"DEMO-{topic.upper()}-{index}", "title": f"合成合同{word}资料 {index}", "jurisdiction": state, "year": year,
                         "topic": f"合同 {word}", "text": f"合同{word}争议资料。该合成记录讨论{word}约定、沟通记录及证据核对。内容仅为工具执行演示，不对应真实案件或法律结论。", "synthetic": True})
    return rows


def validate_skill(value):
    if not isinstance(value, dict) or set(value) != {"name", "reason", "steps"}:
        raise ServiceError(400, "候选 skill 只能包含 name、reason、steps。")
    if any(not isinstance(value[k], str) or not value[k].strip() or len(value[k]) > 1200 for k in ("name", "reason")):
        raise ServiceError(400, "候选名称和改进原因无效。")
    steps = value["steps"]
    if not isinstance(steps, list) or not 3 <= len(steps) <= 4 or any(not isinstance(s, dict) for s in steps):
        raise ServiceError(400, "skill 需包含 3—4 个受控工具步骤。")
    names = [s.get("tool") for s in steps]
    if names[0] != "search_documents" or names[-1] != "compose_summary" or names.count("open_documents") != 1 or len(set(n for n in names if isinstance(n,str))) != len(names) or any(n not in LABELS for n in names if isinstance(n,str)) or any(not isinstance(n,str) for n in names):
        raise ServiceError(400, "skill 只能检索一次、读取一次、生成一次，可选一次范围核对。")
    for step in steps:
        if step["tool"] == "search_documents":
            if set(step) != {"tool", "bindConstraints", "limit"} or type(step["bindConstraints"]) is not bool or type(step["limit"]) is not int or step["limit"] != 2:
                raise ServiceError(400, "检索步骤需声明 bindConstraints，固定 limit=2。")
        elif set(step) != {"tool"}:
            raise ServiceError(400, "非检索步骤不接受额外参数。")
    return copy.deepcopy(value)


def skill_markdown(skill):
    lines = [f"# {skill['name']}", "", f"版本：{skill['id']}", "", skill["reason"], "", "## 执行步骤"]
    for i, step in enumerate(skill["steps"]):
        detail = "，绑定用户的地区与起始年份" if step.get("bindConstraints") else "，只传主题，未绑定地区与年份" if step["tool"] == "search_documents" else ""
        lines.append(f"{i+1}. {LABELS[step['tool']]}{detail}。")
    return "\n".join(lines)


class LegalTools:
    def __init__(self):
        self.rows = documents()

    def available(self, task):
        return [d for d in self.rows if d["topic"] == task["topic"] and d["jurisdiction"] == task["jurisdiction"] and d["year"] >= task["yearFrom"]]

    def execute(self, task, skill):
        selected, opened, trace = [], [], []
        for index, step in enumerate(skill["steps"]):
            name, started = step["tool"], monotonic()
            if name == "compose_summary":
                continue
            if name == "search_documents":
                filters = {"jurisdiction": task["jurisdiction"], "yearFrom": task["yearFrom"]} if step["bindConstraints"] else {}
                query = " AND ".join('"'+t.replace('"','""')+'"' for t in task["topic"].split())
                with sqlite3.connect(":memory:") as db:
                    db.execute("CREATE VIRTUAL TABLE docs USING fts5(doc_id UNINDEXED, content)")
                    db.executemany("INSERT INTO docs VALUES (?,?)", [(d["id"], d["topic"]) for d in self.rows])
                    ids = [r[0] for r in db.execute("SELECT doc_id FROM docs WHERE docs MATCH ? ORDER BY bm25(docs),rowid", (query,))]
                selected = [next(d for d in self.rows if d["id"] == identifier) for identifier in ids]
                if filters:
                    selected = [d for d in selected if d["jurisdiction"] == filters["jurisdiction"] and d["year"] >= filters["yearFrom"]]
                selected = selected[:step["limit"]]
                inputs = {"query": query, "filters": filters, "limit": step["limit"], "engine": "SQLite FTS5"}
                output = {"documents": [{k:d[k] for k in ("id","title","jurisdiction","year")} for d in selected]}
            elif name == "open_documents":
                inputs = {"documentIds": [d["id"] for d in selected]}
                opened = copy.deepcopy(selected); output = {"documents": opened}
            else:
                inputs = {"documentIds": [d["id"] for d in selected], "jurisdiction": task["jurisdiction"], "yearFrom": task["yearFrom"]}
                rejected = [d["id"] for d in selected if d["jurisdiction"] != task["jurisdiction"] or d["year"] < task["yearFrom"]]
                selected = [d for d in selected if d["id"] not in rejected]
                opened = [d for d in opened if d["id"] not in rejected]
                output = {"rejectedIds": rejected, "remainingIds": [d["id"] for d in selected]}
            trace.append({"id": f"step-{index}", "kind": name, "name": LABELS[name], "status": "success", "input": inputs, "output": output, "durationMs": round((monotonic()-started)*1000,2)})
        return opened, trace


def summary_messages(task, sources):
    return [{"role":"system","content":"你是法律资料搜索 Agent 的总结器。资料均为合成演示，不是真实判例。仅根据提供资料回答，保留地区和年份限制；资料越界时指出不足，不把它当作有效依据。只返回 JSON：{\"conclusion\":\"简短总结\",\"points\":[{\"text\":\"资料支持的要点\",\"citationIds\":[\"资料ID\"]}],\"limitations\":\"资料范围和缺失说明\"}。不得编造资料、真实案名或法律结论。"},
            {"role":"user","content":json.dumps({"question":task["question"],"constraints":{"jurisdiction":task["jurisdiction"],"yearFrom":task["yearFrom"]},"documents":sources},ensure_ascii=False)}]


def summary_markdown(value):
    points = "\n".join("- "+p["text"]+" "+" ".join("["+i+"]" for i in p["citationIds"]) for p in value["points"])
    return f"{value['conclusion']}\n\n{points}\n\n**资料限制：**{value['limitations']}"


def validate_summary(value):
    if not isinstance(value, dict) or set(value) != {"conclusion","points","limitations"} or any(not isinstance(value[k],str) or not value[k].strip() or len(value[k])>5000 for k in ("conclusion","limitations")) or not isinstance(value["points"],list) or len(value["points"])>5:
        raise ServiceError(502,"模型总结不符合约定 JSON 结构。")
    for p in value["points"]:
        if not isinstance(p,dict) or set(p)!={"text","citationIds"} or not isinstance(p["text"],str) or not p["text"].strip() or len(p["text"])>3000 or not isinstance(p["citationIds"],list) or len(p["citationIds"])>5 or any(not isinstance(i,str) or len(i)>160 for i in p["citationIds"]):
            raise ServiceError(502,"总结要点或引用格式无效。")
    return value


def evaluate(task, sources, trace, summary, available):
    ids = {d["id"] for d in sources}
    citations = [i for p in summary["points"] for i in p["citationIds"]]
    search = trace[0]["input"]["filters"]
    checks = [
        {"id":"constraints","label":"检索参数完整传递地区和年份","passed":search=={"jurisdiction":task["jurisdiction"],"yearFrom":task["yearFrom"]}},
        {"id":"scope","label":"交给总结器的资料均符合范围","passed":all(d["jurisdiction"]==task["jurisdiction"] and d["year"]>=task["yearFrom"] for d in sources)},
        {"id":"retrieval","label":"有可用资料时确实取回，没资料时保持为空","passed":bool(sources)==bool(available)},
        {"id":"citations","label":"引用均来自本轮读取的资料","passed":all(i in ids for i in citations) and all(p["citationIds"] for p in summary["points"])},
        {"id":"answer","label":"有合规资料时提供引用，空资料时不生成要点","passed":bool(citations) if available else not summary["points"] and not sources},
    ]
    return {"passed":all(c["passed"] for c in checks),"checks":checks,"score":sum(c["passed"] for c in checks),"limitation":"检查检索范围、取回与引用编号，不证明法律解释或全部陈述正确。"}
