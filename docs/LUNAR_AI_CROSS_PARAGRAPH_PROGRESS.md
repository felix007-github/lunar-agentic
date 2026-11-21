# Lunar AI 跨段落编辑进度

> 文档角色：跨段落能力的阶段进度与历史测试证据，不是当前完整能力清单。当前支持范围以 [Lunar AI 编辑能力清单](./LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

> 2026-10-31：后端已迁至 Python Orchestrator，旧 Node 目录已删除。下方
> TypeScript 服务测试是阶段历史；当前后端验证使用 uv/pytest，见
> [Orchestrator README](../services/lunar-api/src/lunar_api/studio/README.md)。

2026-11-03：编辑器已分为 lunar-editor-core、lunar-editor-react 与 App 产品装配，
AI 和 Review 属于 App。当前测试入口为 Jest/jsdom，旧 Stencil/Node 测试数字保留
阶段语境；[文档索引](README.md)列出当前命令、已知失败和待迁移的浏览器 harness。

## Goal

在保持 SourceDocument 单一权威、AI 坐标不可信和可逆历史的前提下，让聊天指令能够安全替换跨越多个段落的连续可见文本。

## Current State

| Area | Status | Progress |
|---|---|---:|
| 同一 SourceTextNode `replace_text` | Done | 100% |
| 同一 SourceUnit 跨 inline `replace_selection` | Done | 100% |
| 同父级连续段落/标题及同一列表的连续 `li` | Done | 100% |
| 跨列表层级/表格/不同父容器 | Deferred | 0% |
| 模型生成多段结构或任意 HTML | Deferred | 0% |

## Overall Progress

`9 / 10 tasks done` · `90%` · `[##################--]`

这里的百分比只统计“跨段落协议”切片，不重复计算已经完成的 P0、P1 和同段 P2。

## Recovery Entry Points

1. 阅读本文档和 `frontend/src/modules/studio/editor/plugins/ai/README.md`。
2. 原阶段已完成；`docs/archive/lunar-ai-cross-paragraph/task-board.xlsx` 只作历史参考，不重新启动旧任务板。
3. 运行 `git status --short --ignored`，保留用户现有 P0/P1/P2 修改。
4. 前端重点检查 `frontend/src/modules/studio/editor/plugins/ai/` 下的 context/protocol/validator/compiler；服务端检查 `services/lunar-api/src/lunar_api/studio/schemas/` 和 `services/lunar-api/src/lunar_api/studio/services/gateway/operations.py`。
5. focused tests 通过后再运行编辑器、Orchestrator 和 app transport 回归；旧页面 E2E 需更新到当前页面后再运行。

## Architecture Slice Map

```mermaid
flowchart LR
    S["PM 跨段落 TextSelection"]
    C["multi_block_text context<br/>父级 + SourceUnit keys + 首尾 source ranges"]
    A["AI Service<br/>模型只返回单段 replacementText"]
    P["replace_block_range proposal"]
    V["编辑器重新校验<br/>版本 / 父级 / 连续单元 / 可见文本"]
    T["PM insertText transaction"]
    SC["Stable-parent structural compiler"]
    SM["可逆 SourceMutationStep<br/>增量 SourceMap"]

    S --> C --> A --> P --> V --> T --> SC --> SM
```

## Phase Plan

| Phase | Scope | Exit Criteria | Status |
|---|---|---|---|
| C1 协议与边界 | 新增 `multi_block_text`、`replace_block_range`、共享 fixtures | 前后端 validator 接受新契约，旧 v1 fixture 不变 | Done |
| C2 编辑器编译 | 同父级连续 `p/h1-h6` 或同一列表下连续 `li`，替换值为无换行纯文本 | Preview、Accept/Reject、SourceDocument、SourceMap、Undo/Redo 全部一致 | Done |
| C3 服务与页面 | Provider 复制可信 target，模型只决定文本；页面自动声明 operation | HTTP/provider/app transport tests 通过 | Done |
| C4 回归与文档 | 成功、stale、非法父级、非连续、换行值、格式化空白 | focused + broad regression 有证据，文档与任务板同步 | Done |
| C5 结构化扩展 | 跨列表层级、表格或生成多个 block | 单独 RFC 后再实施 | Deferred |

## Active Slice

`C1-C4 complete / sibling-text-block-single-text-replacement`

选择这个切片是因为它已经有成熟的 stable-parent structural compiler，可以形成完整用户能力，同时不让模型直接生成 HTML 或任意 ProseMirror 结构。

## Contract

- `multi_block_text.target` 包含共同 `parentSourceKey`、按源码顺序排列的 `sourceUnitKeys`、首尾 `AiTextRangeAnchor` 和带 `\n` block separator 的可见 `expectedText`。
- 首尾必须能通过 SourceMap 精确映射；中间段落由共同父节点的 SourceDocument 子树顺序验证。
- 当前只允许同一直接父节点下连续的 `p`/`h1`–`h6`，或同一 `ul/ol` 下连续的 `li`；源码 tag 与 PM node type 必须匹配。
- `replace_block_range` 必须是 proposal 的唯一 operation。
- replacement `value` 必须是单段纯文本，不允许 `\r` 或 `\n`。
- AI Service 不允许模型返回 sourceKey、offset、parent、SourceUnit keys 或版本号，只复制已校验请求的 target。
- 编辑器接受时重新校验完整版本、源码边界、SourceUnit 连续性和 PM 可见文本，再交给 structural compiler。

## Latest Findings

| Finding | Evidence | Decision |
|---|---|---|
| 结构编译器已覆盖跨块删除、合并、stable-parent 局部投影与 Undo/Redo | `structural-compiler.spec.ts` | AI compiler 复用它，不新建第二套跨块 source mutation 引擎 |
| block 之间的 PM 位置含结构边界，选中文本需要 block separator | ProseMirror `textBetween` 语义 | 跨段 `expectedText` 使用 `textBetween(from, to, '\n', '')` |
| 任意多段输出会引入 block 类型、属性和 identity 分配问题 | 当前模型输出只有 replacementText | C1 只允许单段纯文本，结构化输出延后 |
| 跨段 PM 编辑已经属于结构变化 | 编译后两个段落会合并为一个段落 | 复用 stable-parent structural compiler，不扩张 SourceUnit compiler |
| 服务端无需理解或生成源码坐标 | Provider 可以从已校验 request 复制 target | 模型输入不包含 sourceKey/offset，模型只返回 replacementText |
| 法律正文的定义条目大量使用 `ul > li`，PM 在 `li` 内生成容器 `p` | 页面 `008ea96ea08a4711b087b0d0cf46aa41` 的真实选区 | 将同级 `li` 纳入安全文本块；仍拒绝跨列表层级与表格 |
| Vite 的 HMR 长连接会让 `networkidle0` 永不稳定 | 浏览器 E2E 首轮导航超时 | 以 DOM 加载 + ProseMirror 投影内容作为业务就绪条件 |

## Latest Test Evidence（历史）

| Command | Status | Evidence |
|---|---|---|
| `pnpm typecheck`（html-editor） | Pass | 协议、上下文与结构编译 TypeScript 检查通过 |
| `pnpm exec stencil test --spec` | Pass | 16 suites，163/163；含真实同级 `li` 选区形态、跨段 context/compiler/preview/Undo/Redo 及 source 性能回归 |
| `pnpm typecheck && pnpm test`（AI Service） | Pass | 类型检查通过；36/36，含共享 fixture、Gateway 坐标复制、CR/LF 拒绝和 HTTP 静态注入测试 |
| `pnpm exec tsc -b --pretty false && pnpm test:unit`（app-tool） | Pass | 页面 TypeScript 通过；transport 8/8，自动声明 `replace_block_range` |
| `git diff --check` | Pass | 无空白错误；仅显示仓库现有 Windows 行尾提示 |

## Open Risks

| Risk | Mitigation | Status |
|---|---|---|
| 跨块 decoration 在真实浏览器的显示分片 | Chromium E2E 已覆盖普通文本和同级 `li` 的 preview/accept/reject | Resolved |
| 不同父容器的 LCA 选择可能扩大重建范围 | C1 直接拒绝不同父级 | Mitigated |
| replacement 含换行会暗中创建不明确结构 | 协议和 provider 同时拒绝 CR/LF | Mitigated |
| 格式化源码空白与可见 block separator 不一致 | raw 首尾 range 与 visible expectedText 分开校验 | Mitigated |
| 工作区已有大量用户修改 | 只修改本切片文件，不 reset、不清理无关变更 | Active |

## Update Policy

每次 capability 状态、测试证据、风险、协议决策或 active slice 改变后更新本文档和任务板；只有满足 exit criteria 的任务才能标为 Done。
