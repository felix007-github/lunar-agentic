# Lunar AI 全文批量文本替换 RFC（P5）

> 文档角色：P5 设计记录，不是当前完整能力清单。当前支持范围以 [Lunar AI 编辑能力清单](./LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

状态：Implemented · 2026-08-19

2026-10-31 运行时说明：当前由 Python Orchestrator 实现，旧 Node 目录已删除。
匹配仍按 UTF-16 code unit 和 JavaScript `indexOf` 等价语义执行，不使用 Python
字符串索引直接充当 wire offset。运行与验证见 [Orchestrator README](../services/lunar-api/src/lunar_api/studio/README.md)。

> 2026-11-03 前端边界：协议、候选、提案和预览在 App 的
> `frontend/src/modules/studio/editor/plugins/ai/`；core 只提供通用 Source/编译/版本/历史，
> 通用 React 包只提供适配器和可选扩展。当前源码链路见[数据流](lunar-studio/EDITOR_DATA_FLOW.md)，
> 验证命令与历史记录口径见[文档索引](README.md)。

## 1. 目标

在不扩大模型源码权限的前提下，支持无选区指令中的“把 X 替换为 Y”。直接字面量替换默认作用于全文所有精确匹配，不要求用户额外说“全文”“所有”或“全部”。一次请求生成一个可预览、可整体接受/拒绝、可一次 Undo/Redo 的原子批量修改。

## 2. 非目标

- 不支持正则、模糊、忽略大小写或语言学变体匹配。
- 不支持跨 SourceTextNode、跨 inline 边界的一个匹配词组。
- 不支持超过 100 处的单次批量修改。
- 不支持候选被字符预算或数量上限裁剪时声称完成“全文全部替换”。
- 不新增表格删除、节点删除、属性修改或任意 HTML 生成能力。
- 有非空选区时不允许批量修改选区外内容。

## 3. 设计

模型新增内部输出形态：

```json
{
  "kind": "replace_all_text",
  "matchText": "prepared by",
  "replacementText": "aaaa",
  "summary": "替换全文中的 prepared by"
}
```

模型仍看不到 `sourceKey`、offset、requestId 或版本。Orchestrator 在当前请求携带的完整 `editCandidates` 中执行确定性的字面量匹配，把每处匹配转换成现有 `replace_text` operation：

```json
{
  "type": "replace_text",
  "target": {
    "sourceKey": "来自请求候选的可信 key",
    "from": 12,
    "to": 23,
    "expectedText": "prepared by"
  },
  "value": "aaaa"
}
```

不新增 `lunar-ai-edit/v1` wire operation。现有 v1 已允许一个 proposal 包含最多 100 个不重叠的 `replace_text`，编辑器会基于同一个 `baseVersion` 从后向前应用，并生成一个 `SourceMutationBatch`。

## 4. 安全边界

批量替换只在以下条件全部满足时生成 proposal：

1. `selection.kind === "none"`。
2. `contextScope === "full-document"`。
3. `editCandidatesTruncated === false`。
4. `matchText` 非空，且与 `replacementText` 不同。
5. 每一处匹配都完全位于某个可信 candidate 的 exact SourceMap 区间内。
6. 匹配数量在 1 到 100 之间。
7. 所有 target 按 `sourceKey + from + to` 去重且互不重叠。

任何条件不满足都返回普通消息，不生成部分批量 proposal。

## 5. 匹配语义

- 使用 JavaScript UTF-16 字符偏移，与 SourceDocument 协议一致。
- 使用 `String.indexOf()` 语义进行区分大小写的字面量查找。
- 无选区时，直接的 `把 X 改成 Y`/`replace X with Y` 默认采用全文字面量替换；只有上下文改写、删除或明确指定某一位置时才使用单 candidate 修改。
- 同一 candidate 内允许多个非重叠匹配。
- 匹配完成后从上一匹配末尾继续，行为等价于普通 literal replace-all。
- 浏览器归一化空白、跨 inline 标签或其他 inexact SourceMap 内容不会成为匹配目标。

## 6. 交互

- Preview 展示每一处红删绿增标记。
- 聊天面板明确显示“共 N 处”。
- Accept 一次应用全部 operation。
- Reject 不修改任何内容。
- Preview 后文档发生变化时整批 proposal 变 stale。
- Undo/Redo 一次恢复或重做整批修改。

## 7. 验收标准

- 同一 SourceTextNode 内多个匹配和多个 SourceTextNode 的匹配均能生成完整 operations。
- 候选裁剪、0 个匹配、no-op、超过 100 处时不生成 proposal。
- 有选区时模型即使返回 `replace_all_text` 也不得越界。
- Prompt 和模型 payload 不包含任何源码坐标。
- 编辑器 Preview、Accept、SourceDocument HTML 和一次 Undo/Redo 保持一致。
- Orchestrator、app-tool 和 html-editor 相关回归通过。
