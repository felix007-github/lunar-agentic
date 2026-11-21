"""Editable, isolated examples using the production workflow tools and AI adapter."""
import asyncio
import copy
from time import monotonic
from uuid import uuid4

from lunar_api.loop.core.protocol import ServiceError, required_text
from lunar_api.loop.evolution.summary import model_identity, safe_extract
from lunar_api.loop.evolution.workflow import BASE_WORKFLOW, prepare_workflow
from lunar_api.loop.evolution.workflow_eval import check_workflow_answer, workflow_messages
from lunar_api.loop.storage.store import now


class Playground:
    def __init__(self, service):
        self.service = service
        self.lock = asyncio.Lock()

    def catalog(self):
        cases = self.service.workflow_suite["cases"]
        first = cases[0]
        inputs = {"caseId": first["id"], "question": first["question"], "plan": "current", "action": "preview",
                  "materials": [{"id": s["id"], "text": s["text"], "enabled": True} for s in first["corpus"]]}
        preview = self.prepare(inputs)
        baseline = self.prepare({**inputs, "plan": "baseline"})
        for result in (preview, baseline):
            result.pop("prepared", None)
            result.update(status="complete", text=None, calls=0)
        return {"cases": copy.deepcopy(cases), "defaultInput": inputs, "preview": preview, "baselinePreview": baseline,
                "trials": self.service.repository.trials(), "currentStrategyId": self.service.active()["id"]}

    def prepare(self, value):
        case = next((c for c in self.service.workflow_suite["cases"] if c["id"] == value.get("caseId")), None)
        if not case:
            raise ServiceError(400, "请选择页面提供的演示实例。")
        question = required_text(value.get("question"), "演示问题", 2000)
        plan, action = value.get("plan"), value.get("action")
        if plan not in ("baseline", "current") or action not in ("preview", "answer"):
            raise ServiceError(400, "请选择基线或当前流程，以及预览或生成回答。")
        supplied = value.get("materials")
        if not isinstance(supplied, list) or len(supplied) != len(case["corpus"]):
            raise ServiceError(400, "请保留八条演示材料，通过勾选决定是否使用。")
        expected = {s["id"]: s for s in case["corpus"]}
        seen, corpus, materials = set(), [], []
        for item in supplied:
            if (not isinstance(item, dict) or set(item) != {"id", "text", "enabled"}
                or not isinstance(item["id"], str) or item["id"] not in expected or item["id"] in seen
                or type(item["enabled"]) is not bool or not isinstance(item["text"], str) or len(item["text"]) > 1800):
                raise ServiceError(400, "演示材料标识、勾选状态或正文无效。")
            seen.add(item["id"])
            text = item["text"].strip()
            if item["enabled"] and not text:
                raise ServiceError(400, "使用中的材料不能为空；不使用时请取消勾选。")
            materials.append({"id": item["id"], "text": text, "enabled": item["enabled"]})
        # Browser order is not trusted; use the selected example's fixed chronology and identifiers.
        by_id = {m["id"]: m for m in materials}
        for source in case["corpus"]:
            item = by_id[source["id"]]
            if item["enabled"]:
                corpus.append({**source, "text": item["text"]})
        current = self.service.active()
        strategy = copy.deepcopy(current)
        workflow = current.get("workflow") if plan == "current" else BASE_WORKFLOW
        if plan == "baseline":
            strategy.update(id="baseline-six", workflow=copy.deepcopy(BASE_WORKFLOW))
        prepared = prepare_workflow(corpus, question, workflow)
        messages = workflow_messages(prepared, strategy["instruction"], question)
        return {"caseId": case["id"], "question": question, "plan": plan, "action": action,
                "materials": [by_id[s["id"]] for s in case["corpus"]], "strategy": strategy,
                "model": model_identity(self.service.ai), "messages": messages,
                "contextChars": sum(len(m["content"]) for m in messages),
                **{key: prepared[key] for key in ("sources", "sourceCount", "workflow", "workflowTrace", "coverage", "requiredFields", "notProvided", "retrievableButMissing")},
                "toolCalls": prepared["toolCalls"] - 1, "prepared": prepared}

    async def run(self, value):
        if self.lock.locked():
            raise ServiceError(409, "已有交互演示正在执行，请等待完成。")
        async with self.lock:
            result = self.prepare(value)
            prepared = result.pop("prepared")
            result.update(id=str(uuid4()), createdAt=now(), calls=0, text=None, status="running")
            if result["action"] == "answer" and result["sources"]:
                if not hasattr(self.service.ai, "answer_once") or not self.service.ai.public().get("configured"):
                    raise ServiceError(503, "模型未配置，仍可使用零调用的检索预览。")
                result["calls"] = 1
                result["toolCalls"] += 1
                result["workflowTrace"][-1]["status"] = "running"
            self.service.repository.save_trial(result)
            try:
                if result["action"] == "answer":
                    if result["sources"]:
                        started = monotonic()
                        answer = await asyncio.wait_for(self.service.ai.answer_once(result["messages"]), 90)
                        if not isinstance(answer, str) or not answer.strip() or len(answer) > 30_000:
                            raise ServiceError(502, "模型返回内容无效或过长。")
                        result["workflowTrace"][-1].update(status="done", elapsedMs=round((monotonic()-started)*1000, 2))
                        result.update(text=answer, evaluation=check_workflow_answer(answer, prepared))
                    else:
                        result.update(text=safe_extract([]), noSources=True)
                        result["workflowTrace"][-1].update(status="skipped", reason="没有选用材料，不调用模型。")
                result.update(status="complete", finishedAt=now())
            except asyncio.CancelledError:
                result.update(status="interrupted", error="演示被中断，不自动重发模型调用。", finishedAt=now())
                result["workflowTrace"][-1]["status"] = "interrupted"
                raise
            except Exception as error:
                result.update(status="failed", error=error.message if isinstance(error, ServiceError) else "交互演示失败或超时。", finishedAt=now())
                result["workflowTrace"][-1]["status"] = "failed"
                raise ServiceError(502, result["error"]) from error
            finally:
                self.service.repository.save_trial(result)
            return result
