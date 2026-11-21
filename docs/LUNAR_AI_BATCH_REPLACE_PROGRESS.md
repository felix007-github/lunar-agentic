# Lunar AI 全文批量文本替换进度（P5）

> 文档角色：P5 阶段进度与历史测试证据，不是当前完整能力清单。当前支持范围以 [Lunar AI 编辑能力清单](./LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

> 2026-10-31：服务实现已迁至 Python Orchestrator，旧 Node 目录已删除。下方
> `pnpm` 服务测试及旧页面 E2E 是原阶段证据；当前运行和验证入口见
> [Orchestrator README](../services/lunar-api/src/lunar_api/studio/README.md)。

2026-11-03：编辑器已分为 lunar-editor-core、lunar-editor-react 与 App 产品装配，
AI 和 Review 属于 App。当前测试入口为 Jest/jsdom，旧 Stencil/Node 测试数字保留
阶段语境；[文档索引](README.md)列出当前命令、已知失败和待迁移的浏览器 harness。

## Goal

实现无选区、完整全文候选上的安全字面量批量替换，并复用现有多 operation Proposal、Preview、SourceMutationStep 和 Undo/Redo 链路。

## Overall Progress

`7 / 7 tasks done` · `100%` · `[####################]`

## Recovery Entry Points

1. 阅读 `docs/LUNAR_AI_BATCH_REPLACE_RFC.md`。
2. 检查 `services/lunar-api/src/lunar_api/studio/schemas/contracts/model_output.json`、`services/lunar-api/src/lunar_api/studio/services/gateway/prompts.py` 和 `services/lunar-api/src/lunar_api/studio/services/gateway/operations.py`。
3. 前端入口为 `frontend/src/modules/studio/components/Assistant/ai/transport.ts`。旧 `ai-editor-e2e.mjs` 仍访问已删除页面，需迁移后再作为浏览器验证。
4. 运行 `git status --short`，保留工作区中不属于 P5 的已有修改。
5. 完成定向测试后再运行 core、共享 React、App 编辑集成和 Orchestrator 的受影响回归；后端使用 `uv run --locked pytest -q`。

## Phase Plan

| ID | Phase | Exit Criteria | Status |
|---|---|---|---|
| P5-001 | RFC 与安全边界 | 字面量语义、完整候选、100 操作上限和退化行为明确 | Done |
| P5-002 | 模型输出 | 严格解析 `replace_all_text`，Prompt 明确何时使用 | Done |
| P5-003 | 可信展开 | Service 将全部字面匹配展开为可信 `replace_text` operations | Done |
| P5-004 | 批量预览体验 | 页面显示修改数量并保留逐处 diff | Done |
| P5-005 | Provider/协议测试 | 成功、同节点多匹配、裁剪、no-op、超限、hard-lock | Done |
| P5-006 | 浏览器 E2E | 多位置 Preview/Accept/Source HTML/单次 Undo | Done |
| P5-007 | 全量回归与交付 | broad tests、diff check、文档和任务板同步 | Done |

## Active Slice

`P5 complete / trusted-literal-batch-replacement`

## Architecture Slice Map

```mermaid
flowchart LR
    U["无选区全文替换指令"]
    C["完整 exact candidates"]
    M["模型输出 matchText + replacementText"]
    S["AI Service 字面量扫描"]
    O["1..100 个可信 replace_text"]
    P["批量 Preview"]
    A["一次 Accept / Undo"]

    U --> C --> M --> S --> O --> P --> A
```

## Open Risks

| Risk | Mitigation | Status |
|---|---|---|
| 候选被裁剪却只替换部分文档 | `editCandidatesTruncated !== false` 时拒绝批量 proposal | Mitigated |
| 模型漏列 candidateId | 模型不枚举 ID，由 Service 扫描全部可信 candidates | Mitigated |
| 跨 inline 文本被遗漏 | 明确限定为单个 exact candidate 内字面匹配 | Accepted boundary |
| inline 密集长文档超过 1000 候选或被重复 blockText 挤占预算 | 协议上限提升至 5000；先保留全部 exact candidate，再按剩余预算添加 blockText | Mitigated |
| 过多匹配造成无界 proposal | 超过 100 处整批拒绝 | Mitigated |
| 批量修改无法整体撤销 | 复用一个 Proposal + 一个 SourceMutationBatch | Mitigated |
| `app-tool` 全仓 lint 基线未清零 | P5 两个改动文件定向 ESLint 通过；全仓仍有 10 个本阶段外既有错误，单独治理 | Existing debt |

## Latest Test Evidence（历史）

| Gate | Result | Evidence |
| --- | --- | --- |
| `pnpm typecheck`（AI Service） | Pass | 模型输出和 Provider TypeScript 检查通过 |
| `pnpm test`（AI Service） | Pass | 44/44；含三处展开、同 candidate 多匹配、裁剪、no-op、0 匹配、超限和选区 hard-lock |
| 真实 Gateway 中文指令 | Pass | `将 prepared by 替换为 aaa` 在页面 `3b687...` 的两个真实段落形态上返回 2 个 operation |
| `pnpm run test:unit`（app-tool） | Pass | 9/9 transport tests |
| `pnpm run build`（app-tool） | Pass | `tsc -b` 与 Vite production build 通过 |
| `pnpm exec eslint ...AiEditAssistant.tsx ...ai-editor-e2e.mjs` | Pass | P5 改动文件无 ESLint 问题；`eslint .` 的 10 个错误均位于本次未改文件 |
| `pnpm run test:e2e:ai`（app-tool） | Pass | Chromium 覆盖三处 Preview、Accept、SourceDocument HTML 写回与一次 Undo 整批恢复 |
| `pnpm test`（html-editor） | Pass | 16/16 suites，170/170 tests；含 1500 个 inline candidate、预算优先级、多 operation compiler、SourceMap 和 history |
| 页面 `3b687...` 数据核对 | Pass | 1461 个非空 SourceText、约 8.4 万 exact 文本字符，低于新 5000/100000 双上限；原始 HTML 含 2 个 `prepared by` |

## Delivered Artifact

- `docs/archive/lunar-ai-batch-replace/task-board.xlsx`：Summary、Tasks、Evidence、Risks 四张工作表，公式汇总完成率与测试门禁。

## Update Policy

协议、行为、测试证据或风险变化后同步更新本文档和 P5 task board；未达到 Exit Criteria 的任务不得标记 Done。
