# Lunar AI 智能全文定位 RFC（P4）

> 文档角色：P4 设计记录，不是当前完整能力清单。当前支持范围以 [Lunar AI 编辑能力清单](./LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

状态：已实现 · 2026-08-19

2026-10-31 运行时说明：服务已迁至 Python Orchestrator，原 Node 目录已删除。
下文保留 P4 的设计边界；聊天持久化、SSE 和文本向量缓存已由后续实现补齐，
不属于当前待实现项。配置与验证见 [Orchestrator README](../services/lunar-api/src/lunar_api/studio/README.md)。

> 阶段边界：本 RFC 的“非目标”描述 P4 实现时点。后续 P5/P6 已增加受约束的
> 原子多目标编辑、全文字面操作和大文档混合检索；这些后续能力不回写为 P4
> 的原始设计目标。当前支持范围以
> [Lunar AI 编辑能力清单](./LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

> 2026-11-03 前端边界：协议、候选、提案和预览在 App 的
> `frontend/src/modules/studio/editor/plugins/ai/`；core 只提供通用 Source/编译/版本/历史，
> 通用 React 包只提供适配器和可选扩展。当前源码链路见[数据流](lunar-studio/EDITOR_DATA_FLOW.md)，
> 验证命令与历史记录口径见[文档索引](README.md)。

## 1. 目标

在不改变 SourceDocument 单一权威的前提下，让 AI 编辑具备两种明确行为：

1. 用户存在非空文本选区时，选区是硬目标；AI 可以读取上下文，但不能改到选区外。
2. 用户没有选区时，AI 可以根据当前指令、最近对话和受预算约束的全文候选，选择一个可验证的文本目标并生成预览。

## 2. 非目标

- 不允许模型返回 `sourceKey`、UTF-16 offset、文档版本或任意 HTML。
- 不允许一次无选区请求修改多个不连续目标。
- 不在 P4 里解决超过上下文预算的二阶段向量检索。
- 不让 Orchestrator 保存或同步一份 SourceDocument。
- 不绕过编辑器现有 Preview、Accept/Reject、stale 检查和 Undo/Redo。

## 3. 权威边界

```mermaid
flowchart LR
    SD["SourceDocument\n唯一源码权威"]
    SM["SourceMap\nSource ↔ PM 精确映射"]
    CTX["P4 上下文构建器\n选区或全文候选"]
    AI["LLM\n只选 candidateId + replacementText"]
    RES["AI 服务\n解析可信候选目标"]
    PRE["编辑器预览\n版本/原文/映射复验"]
    MUT["SourceMutationStep\n接受后写入"]

    SD --> SM --> CTX --> AI --> RES --> PRE --> MUT --> SD
```

模型输出中的 `candidateId` 是单次请求内的不透明 ID。Orchestrator 只允许将它解析为请求里已有的可信 target；模型不能创建 target。

## 4. 协议增量

### 4.1 Context scope

新增 `full-document`。旧的 `focused-block`、`surrounding` 和 `document-outline` 保持兼容。

### 4.2 无选区

普通光标不再伪装成长度为 0 的 `text` 选区，而是发送：

```json
{ "selection": { "kind": "none" } }
```

光标所在 block 仍可作为 `focusNode`，用于局部语义提示。

### 4.3 全文候选

每个候选代表一个可精确映射的 SourceTextNode：

```json
{
  "candidateId": "candidate-17",
  "tagName": "p",
  "text": "The editable source text",
  "blockText": "The complete visible paragraph context",
  "target": {
    "sourceKey": "source-text-key",
    "from": 0,
    "to": 24,
    "expectedText": "The editable source text"
  }
}
```

`target` 只在可信协议层流转。发给模型时必须删除 `target`，模型只看到 candidateId、tagName、text 和 blockText。

选择 SourceTextNode 而不是整个 paragraph 作为修改目标，是为了避免无选区编辑把 `<b>`、`<a>` 等 inline 结构整体压平成纯文本。

## 5. 模型输出

有非空文本选区：

```json
{ "kind": "replace_selection", "replacementText": "...", "summary": "..." }
```

无选区：

```json
{
  "kind": "replace_candidate",
  "candidateId": "candidate-17",
  "replacementText": "...",
  "summary": "..."
}
```

无法唯一定位、候选被裁剪或指令需要跨多个候选时，模型必须返回普通 `message`，不得猜测。

## 6. 对话引用

已接受或拒绝的预览在对话历史中附带结构化 `edit.before` 和 `edit.after`。后续的“把刚才那句再简化”可以结合当前全文候选重新定位；历史文本只提供语义提示，不复用旧 sourceKey 或旧 offset。

## 7. 预算与退化

- 全文候选和 blockText 计入现有 context character budget。
- 候选必须完整加入，禁止截断 candidate text 后仍把它当作可编辑 target。
- 达到字符或候选数量上限时设置 `editCandidatesTruncated=true`。
- 没有合法候选时，Orchestrator 不调用模型，返回可操作提示。
- 模型返回未知 candidateId、模式不匹配或 no-op 时只返回消息，不生成 proposal。

## 8. 验收标准

- 有选区：模型即使返回 candidate 也不能修改选区外。
- 无选区：模型选择已发送 candidate 后，服务端生成可信 `replace_text` proposal。
- 未知/歧义 candidate 不生成 proposal。
- candidate prompt 不包含 sourceKey、offset、requestId 或文档版本。
- 光标状态构建 `selection:none`，同时保留 focus block。
- 候选预算只保留完整项并正确报告裁剪。
- Preview、Accept/Reject、stale、SourceDocument、SourceMap、Undo/Redo 继续走现有链路。
- 编辑器、Orchestrator、app transport 的 focused tests 与 broad regression 全部通过。

## 9. 延后项

- 超大文档的二阶段检索（摘要/目录定位 → 局部候选展开）。
- 一次编辑多个不连续 candidate。
- AI 生成结构化 block、属性或 HTML。
- 服务端持久化会话和生产部署联调。
