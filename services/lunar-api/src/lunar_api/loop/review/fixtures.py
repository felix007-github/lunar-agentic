"""Synthetic log fixture: not an actual legal opinion, citation or model execution."""


def sample_record():
    return {"schemaVersion": 1, "source": {"platform": "法律搜索演示", "recordId": "jurisdiction-mismatch-v1", "kind": "synthetic"},
            "title": "限定甲地区检索，却引用乙地区资料（合成）", "taskType": "法律资料检索",
            "messages": [
                {"id": "u1", "role": "user", "content": "请只检索甲地区 2024 年以后的合同交付争议资料，列出相关依据。这里的地区和案例均为虚构测试数据。"},
                {"id": "a1", "role": "assistant", "content": "找到一条合同交付争议资料，可供参考：**合成案例：交付条款争议**，乙地区，2021 年。[DEMO-DOC-1]\n\n此回答为预置的错误示例，用于检查是否遵守检索范围。"},
                {"id": "u2", "role": "user", "content": "我限定的是甲地区、2024 年以后，你为什么引用乙地区 2021 年的资料？"},
                {"id": "a2", "role": "assistant", "content": "该资料不符合你要求的地区和时间范围，应当重新检索。本轮未提供重新检索结果。"}],
            "turns": [
                {"requestId": "synthetic-request-1", "userMessageId": "u1", "assistantMessageId": "a1", "coverage": "complete",
                 "model": "未调用模型 · 合成记录", "workflowVersion": "search-demo-v1", "steps": [
                     {"id": "route", "kind": "routing", "name": "识别任务与限制", "status": "success", "durationMs": 18,
                      "input": {"messageId": "u1"}, "output": {"task": "lunar_api.search", "jurisdiction": "甲地区", "yearFrom": 2024}},
                     {"id": "search", "kind": "search", "name": "执行法律资料检索", "status": "success", "durationMs": 120,
                      "input": {"query": "合同 交付 争议", "filters": {"jurisdiction": "乙地区", "yearFrom": 2020}},
                      "output": {"documents": [{"id": "DEMO-DOC-1", "title": "合成案例：交付条款争议", "jurisdiction": "乙地区", "year": 2021, "excerpt": "本段为合成资料，不对应任何真实案例或裁判结论。"}]}},
                     {"id": "select", "kind": "selection", "name": "选择回答依据", "status": "success", "durationMs": 9,
                      "input": {"candidateIds": ["DEMO-DOC-1"]}, "output": {"selectedIds": ["DEMO-DOC-1"], "scopeRecheck": False}},
                     {"id": "generate", "kind": "generation", "name": "生成回答与引用", "status": "success", "durationMs": 230,
                      "input": {"documentIds": ["DEMO-DOC-1"], "instruction": "根据检索资料回答并引用编号。"},
                      "output": {"assistantMessageId": "a1", "citationIds": ["DEMO-DOC-1"], "usage": {"inputTokens": 210, "outputTokens": 62}}}]},
                {"requestId": "synthetic-request-2", "userMessageId": "u2", "assistantMessageId": "a2", "coverage": "missing",
                 "model": "未调用模型 · 合成记录", "workflowVersion": "未记录", "steps": []}]}
