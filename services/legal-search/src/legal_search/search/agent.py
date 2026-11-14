import json
from time import monotonic
from uuid import uuid4

from legal_search.core.protocol import parse_object
from legal_search.search.tools import LABELS, LegalTools, evaluate, summary_markdown, summary_messages, validate_skill, validate_summary


class SearchAgent:
    def __init__(self):
        self.tools=LegalTools()

    async def execute(self,task,skill,call,on_tools=None):
        sources,trace=self.tools.execute(task,skill)
        if on_tools is not None:
            await on_tools(sources,trace)
        messages=summary_messages(task,sources)
        raw=None; started=monotonic()
        if sources:
            raw=await call(messages)
            summary=validate_summary(parse_object(raw))
        else:
            summary={"conclusion":"合成资料库中未检索到符合本轮工具条件的资料。","points":[],"limitations":"本轮没有模型生成；未连接真实法律数据库，不代表实际不存在相关法律依据。"}
        trace.append({"id":"summary","kind":"compose_summary","name":LABELS["compose_summary"],"status":"success" if sources else "skipped",
                      "durationMs":round((monotonic()-started)*1000,2),"input":{"messages":messages,"modelCalled":bool(sources)},"output":summary})
        return {"id":str(uuid4()),"task":task,"skillId":skill["id"],"sources":sources,"trace":trace,"messages":messages,"raw":raw,"summary":summary,
                "text":summary_markdown(summary),"calls":int(bool(sources)),"evaluation":evaluate(task,sources,trace,summary,self.tools.available(task))}
