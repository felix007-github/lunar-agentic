# Lunar AI 智能全文定位进度（P4）

> 文档角色：P4 阶段进度与历史测试证据，不是当前完整能力清单。当前支持范围以 [Lunar AI 编辑能力清单](./LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。
>
> 阶段说明：本文中“超大文档仍需要后续二阶段检索”的 Active 项是 P4
> 完成时的历史结论；后续 P6 已实现混合检索。P6 的当前实现与外部验收状态见
> [`LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md`](./LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md)。

> 2026-10-31：后端运行时已迁至 Python Orchestrator，原 Node 目录已删除。
> 本文测试数字保留为 P4 历史证据；当前配置与验证见
> [Orchestrator README](../services/lunar-api/src/lunar_api/studio/README.md)。

2026-11-03：编辑器已分为 lunar-editor-core、lunar-editor-react 与 App 产品装配，
AI 和 Review 属于 App。当前测试入口为 Jest/jsdom，旧 Stencil/Node 测试数字保留
阶段语境；[文档索引](README.md)列出当前命令、已知失败和待迁移的浏览器 harness。

## 目标

实现“有选区锁定选区、无选区从全文智能定位”的安全 AI 编辑闭环，同时维持 SourceDocument 单一权威和编辑器最终校验。

## 总体进度

`8 / 8 个任务已完成` · `100%` · `[####################]`

## 恢复工作入口

1. 阅读 `docs/LUNAR_AI_SMART_CONTEXT_RFC.md`。
2. P4 已完成；`docs/archive/lunar-ai-smart-context/task-board.xlsx` 只保留历史证据，后续问题按[当前实现入口](README.md)定位。
3. 运行 `git status --short`，保留工作区中已经完成的 P0-P3 修改。
4. 编辑器入口为 `frontend/src/modules/studio/editor/plugins/ai/context-builder.ts`、同目录 `protocol.ts`；聊天入口为 `frontend/src/modules/studio/components/Assistant/chat/Assistant.tsx`。服务入口为 `services/lunar-api/src/lunar_api/studio/services/gateway/` 的 `prompts.py`、`provider.py` 与 `operations.py`。
5. 先跑 focused tests，再跑编辑器、Orchestrator 和前端应用回归。旧页面浏览器 harness 需迁移，不能直接照搬下方历史 E2E 结果。

## 阶段计划

| ID | 阶段 | 完成标准 | 状态 |
|---|---|---|---|
| P4-001 | RFC 与安全边界 | 选区优先级、候选 target、预算和歧义降级写入 RFC | 已完成 |
| P4-002 | 共享协议 | `full-document`、candidate、conversation edit hint 前后端 schema 一致 | 已完成 |
| P4-003 | 编辑器上下文 | 光标为 `none`；按源码顺序生成完整、精确、受预算约束的候选 | 已完成 |
| P4-004 | 模型适配 | Prompt 不暴露坐标，输出支持 `replace_candidate` | 已完成 |
| P4-005 | 可信解析 | AI 服务只把已存在 candidateId 解析成 request target | 已完成 |
| P4-006 | 页面体验 | 默认智能全文；选区/无选区提示与预算状态清晰 | 已完成 |
| P4-007 | 对话引用 | 预览携带 before/after，后续请求可进行语义引用 | 已完成 |
| P4-008 | 回归验收 | 定向检查、广泛检查、diff 检查、文档和任务板同步 | 已完成 |

## 当前切片

`P4 complete / additive-v1-smart-document-candidates`

## 决策

| 决策 | 原因 |
|---|---|
| 继续使用 `lunar-ai-edit/v1` 的 additive fields | 新字段可选，旧请求保持可解析 |
| candidate 修改单个 SourceTextNode | 避免无选区修改压平 inline HTML 结构 |
| 模型只见 candidateId 和文本 | 防止模型创建或篡改 source 坐标 |
| 历史保存 before/after 文本，不保存旧坐标 | 文档修改后旧坐标会过期，文本仍可作为语义线索 |
| 歧义返回 message | 未唯一定位时不应生成可应用 proposal |
| 超预算只加入完整 candidate | 截断文本无法与可信 target 严格对应 |

## 测试证据（历史）

| 命令 | 状态 | 证据 |
|---|---|---|
| `pnpm typecheck`（html-editor） | 通过 | P4 protocol/context TypeScript 检查通过 |
| `pnpm exec -- stencil test --spec` | 通过 | 16 个 suite，166/166；包含光标 none、格式化空白候选、预算和 1000 段性能 |
| `ai-context-1000-document-candidates` | 通过 | 1000 个段落 / 1000 个候选：292.09 ms；一次性 SourceMap 索引 |
| `pnpm typecheck && pnpm test`（AI 服务） | 通过 | 类型检查通过；41/41；包含 prompt 隔离、可信 candidate 解析、歧义/no-op/hard-lock |
| `pnpm exec tsc -b --pretty false && pnpm test:unit`（app-tool） | 通过 | 页面 TypeScript 通过；transport/history 9/9 |
| `pnpm test:e2e:ai`（app-tool） | 通过 | Chromium 覆盖无选区全文候选 → 预览 → 接受 → SourceDocument HTML |
| `git diff --check` | 通过 | 无空白错误；仅有仓库既有的 Windows 行尾提示 |
| `docs/archive/lunar-ai-smart-context/task-board.xlsx` | 通过 | Summary/Tasks/Evidence/Risks 四个 sheet 已完成渲染检查，公式无错误 |

## 风险

| 风险 | 缓解措施 | 状态 |
|---|---|---|
| 超大法律文档超过 100K 上下文 | 明确裁剪；二阶段检索单独进入后续 RFC | 历史风险；已由 P6 接管 |
| 多个候选文字相同导致误定位 | 把完整 blockText 和对话历史发给模型；不确定时必须返回消息 | 进行中 |
| inline 结构被整段替换丢失 | candidate target 限制到可精确映射的单个 SourceTextNode | 已缓解 |
| 模型试图返回 sourceKey/offset | 严格 model-output schema；prompt 完全移除 target | 已缓解 |
| 工作区包含 P0-P3 未提交修改 | 不 reset、不 clean，只在现有实现上追加 P4 | 进行中 |

## 最新发现

| 发现 | 证据 | 决策 |
|---|---|---|
| 单个 paragraph 作为无选区 target 会压平 inline HTML | `<p>Beta <b>Gamma</b></p>` candidate spec | 候选以 SourceTextNode 的 exact 连续区间为 target，blockText 只提供语义上下文 |
| 格式化 HTML 中有意义文本和归一化空白可位于同一个 SourceTextNode | `Alpha \n  <b>Beta</b>` spec | 合并连续 exact spans；跳过 inexact 空白，不放弃整个 SourceTextNode |
| 对每个候选调用 SourceMap 全表查询会退化成 O(n²) | 1000 段性能审查 | 每个请求只物化一次 element ranges/text spans，并建立 Map 索引 |
| stale 浏览器用例在列表末尾输入 `!` 后当前真实文本是 `Keep!` | Chromium E2E | P4 必须始终基于最新 SourceDocument 候选，而不是初始 fixture 文本 |
| 历史坐标在接受编辑后会过期 | generation/revision 与 preview 生命周期 | 只保存 before/after 文本作为语义线索，下一轮重新从当前 source 定位 |

## 延后处理的边界

P4/P5 当前使用“受 100000 个内容字符、最多 5000 个候选约束的一阶段全文定位”。候选预算优先保证完整 exact 文本索引，剩余预算才补充 blockText。超过这两个硬上限的任意规模文档仍需要后续二阶段检索/索引协议。

## 更新规则

每次协议、实现状态、测试证据或风险改变后，同步更新本文档与 P4 task board；未达到 Exit Criteria 的任务不得标记 Done。
