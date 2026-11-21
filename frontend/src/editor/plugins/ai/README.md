# Lunar AI 编辑协议 v1

这套协议定义聊天后端与 Lunar 编辑器之间的 JSON 边界。它只表达 AI 的修改意图，不直接修改 ProseMirror、SourceDocument 或 SourceMap。

> 文档职责：本文只维护编辑器侧协议、校验、编译和预览细节。当前完整能力、限制与 selection 权限以 [`docs/LUNAR_AI_EDITOR_CAPABILITIES.md`](../../../../../docs/LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

## 当前模块边界

本目录是 lunar-agent App 插件，随产品工厂显式安装。上下文、协议、可信提案校验、
摘要模板和 Preview 都留在 App；core 只提供通用 source/compiler/history/扩展能力。
公式节点与 MathLive 视图来自共享 math 扩展，ProseMirror API 从
`@mache-hangar/lunar-editor-core/pm` 导入；不能反向把此目录导入基础包。

聊天传输位于 `src/services/ai-editor`，显示组件位于 `src/components/assistant` 与 `src/components/markdown`，模型、目标绑定、检索与轮次
持久化编排位于 Lunar API 的 Studio 模块。SSE delta 只显示文字，只有最终校验通过的
结果可以进入预览；用户 Accept 后才写入编辑器。

## 通用结构编辑

结构请求通过 `node-operations.ts` 的节点目录和类型化内容树、`node-compiler.ts` 的
通用执行器处理。模型选择 request-local 节点 ID，后端绑定 source 目标；插入、替换、
删除和移动共用组件库结构编译、版本校验、只读预览及 Undo/Redo。
具体动作、预算和当前边界以统一能力清单为准；不为具体标题、表格名称或用户措辞加分支。

## 核心约束

1. 协议版本固定为 `lunar-ai-edit/v1`。
2. v1 支持 `replace_text`、`format_selection`、`replace_selection`、`replace_block_range`、`set_math_latex`、`insert_math` 、`upsert_summary` 和 `edit_node`：前六项分别对应单 SourceTextNode 文本替换、可信文本范围安全 inline 格式增删、单 SourceUnit 跨 inline 替换、同父级连续段落/标题选区、单个可信公式节点的 LaTeX 属性更新，以及相对单文本选区插入一个行内公式。`upsert_summary` 不接受模型 HTML，而是让编辑器将结构化摘要字段确定性渲染为 `document-summary-v1` 并插入文首或更新已有摘要。多个互不重叠的 `format_selection` 可以组成纯格式原子批次。旧 `wrap_selection` 仅作为 deprecated proposal 兼容入口保留，新请求不再广告它。
3. `sourceKey` 是当前 document generation 中的不透明定位符，AI 不能自行编造。
4. 所有偏移都是 `utf16-code-unit`，与 JavaScript `String.length` 和 SourceTextNode 的 offset 语义一致。
5. proposal 必须回显请求的 `requestId` 和 `baseVersion`。
6. `expectedText` 必须与 `[from, to)` 的基础版本文本完全一致。
7. 同一 proposal 中所有 target 都相对于同一个 `baseVersion`，不采用逐条累积 offset。
8. 同一个 SourceTextNode 上的操作不能重叠；同一位置的多个插入也属于歧义操作。
9. proposal 是惰性的。只有编辑器完成版本、目标、文本和权限校验后才能应用。
10. AI 没有建议修改时应返回普通聊天回复，而不是包含空 operations 的 proposal。Gateway 直接返回的有界纯文本或缺少 `kind` 的 message-only JSON 可由 Orchestrator 安全归一化为 `message`；带编辑 `kind` 的输出仍须完整通过严格 Schema，纯文本路径不能生成 proposal。
11. 单个 proposal 最多包含 100 个操作，避免异常 AI 输出造成无界工作量。
12. 当前请求始终携带最新 SourceDocument 版本和上下文；历史对话只能辅助理解，不能覆盖当前 source 快照。
13. 历史最多保留 6 个已完成 exchange、共 12000 个内容字符；待确认 proposal 不进入历史，接受或拒绝后才记录结果。
14. 可选上下文内容受字符预算约束，精确选区 `expectedText` 是校验锚点，不会被上下文预算截断。
15. `replace_selection`、deprecated `wrap_selection`、`replace_block_range`、`insert_math` 和 `upsert_summary` 必须是 proposal 中唯一的 operation；多个互不重叠的 `format_selection` 可组成纯格式批次，但不能与其他 operation 类型混批。`set_math_latex` 可以与互不重叠的 `replace_text` 或其他公式更新组成原子批次，任一目标失效时整批拒绝，不允许只应用一部分。
16. 跨 inline 选区只要求首尾具有 exact SourceMap 定位；中间 ranges 按 SourceUnit 源码树顺序校验。这样可以兼容 PM inline node 的结构位置以及浏览器空白折叠。
17. `replace_block_range` 只支持同一直接 SourceDocument 父节点下连续的 `p`/`h1`–`h6`，或同一 `ul/ol` 下连续的 `li`；替换值不得包含 CR/LF，接受后这些 SourceUnit 会合并为第一个文本 block（段落、标题或列表项）。
18. P4 普通光标生成 `selection:none`。`full-document` 上下文可携带最多 5000 个完整、精确映射的文本候选；模型只能选择 request-local candidateId，不能生成 target。
19. 请求中的非空文本选区始终是硬目标；即使请求携带全文候选，模型也不能改到选区外。App 可先用独立的 AI `scope-resolution` 请求结合当前指令和对话语义判断作用域；只有返回 `document` 时，才可通过 `selectionScope: "document"` 只读构建 `selection:none` 正式上下文。这个过程不改变编辑器中的实际 UI 选区。
20. 候选按 SourceTextNode 的连续 exact SourceMap 区间生成，避免整段替换压平 `<b>`、`<a>` 等 inline 结构；无法精确映射的浏览器归一化空白不会成为 target。
21. P5 的“全文全部替换”和“全文全部格式化”不新增 wire operation。Orchestrator 把每个可信字面匹配分别展开为现有 `replace_text` 或纯 `format_selection` 批次；格式化语义用 `targetScope: matches` 表示词组本身，用 `targetScope: containing-blocks` 表示所有包含该词组的完整文本块。初始候选不完整或需要完整文本块时，App 根据服务端返回的精确字面目标重建完整候选并再次请求。编辑器统一校验后把整组操作编译成一个 `SourceMutationBatch`，因此一次接受、一次 Undo/Redo 保持原子性。
22. 公式 NodeSelection 生成 `selection.kind: "math"`；文字或容器选区内的公式按选区顺序生成 request-local `mathEditCandidates`；无选区的智能全文请求则按全文顺序生成同类候选。模型只接收 candidateId、作用域、顺序和 `display + latex`，服务端保存可信 source target，并把“第一个/第二个公式”等模型结果解析为唯一 `set_math_latex`。原文字/容器选区保持不变，因此整段替换、选区内公式修改与全文公式定位可以兼容。
23. P6 为大文档提供完整 block retrieval catalog。Qdrant 多语言 dense 与 BM25+ 只返回 opaque chunkId，编辑器在同一 generation/revision 下重新展开 exact candidates；向量命中不能直接成为 Source target。
24. P7 的 `insert_math` 只接受一个非空 `selection.kind: "text"` 作为可信锚点，只能选择 `before`/`after`，且只创建 `math_inline`。模型只返回相对位置和无定界符 LaTeX；Orchestrator 绑定当前选区的 source target，编辑器再通过 SourceUnit compiler 创建公式节点并同步 SourceDocument。当前不支持块公式、跨 inline/跨段选区、无选区插入或与其他 operation 混合。
25. 单个 `format_selection` 接受一个非空可信文本锚点；直接选区格式化仍要求 `selection.kind: "text"`，全文候选格式化则由服务端把可信候选绑定为多个锚点。`addTags`、`removeTags` 必须同时存在、各自唯一、彼此互斥且合计非空；标签只允许 `b`、`i`、`u`、`s`、`mark`、`code`、`sup`、`sub`。一次可添加多个标签，也可只移除指定祖先格式并保留其他标签；结果不能同时包含 `sup` 与 `sub`。局部移除只会拆分无属性且语义可安全拆分的普通格式 wrapper；`q`、`bdi`、`ruby`、链接、审阅节点等语义 inline 即使无属性也会拒绝拆分，带属性的待移除 wrapper 或 inline 节点同样拒绝，避免复制、丢失或改变语义。实际节点变换已抽到 `@mache-hangar/lunar-editor-core/formatting`，由 AI proposal 和手动选区工具栏共同调用；SourceUnit 规范化会把新 inline 边界上可折叠的 U+0020 普通空格移到 wrapper 外（字符位置和可见文本不变）；NBSP、Tab 和换行不做这种处理。
26. 摘要专用请求在 `selection:none` 下构建 `semantic-blocks/v1`，不发送 `editCandidates`、source target 或原始 HTML。小文档直接发送完整结构；超过单次预算时，App 按检索目录的阅读顺序组成约 60K 正文字符的组，再用同版本 opaque chunk ID 重建每个完整语义分块。由于 block ID、父子关系、章节路径和结构字段也会占用模型上下文，App 会在调用模型前测量每组实际序列化后的模型用户 Prompt；超过 90K 时按阅读顺序自动二次拆分。最多允许 64 个 Map 分块，所有有序中间摘要完整返回后才执行 Reduce 并广告最终 `upsert_summary`。模型只返回英文 `overview`、`keyPoints`；编辑器负责 HTML 转义和固定模板渲染。Preview widget 与接受后的 SourceDocument 共用同一个模板生成器和 CSS class，首次生成时插入文首，再次生成时只更新唯一的 `section[data-content-type="ai-summary"]`。该区域从后续全文上下文和检索目录中排除，避免摘要反复总结自身。

## 请求

```json
{
  "protocolVersion": "lunar-ai-edit/v1",
  "offsetUnit": "utf16-code-unit",
  "requestId": "request-103",
  "conversationId": "conversation-8",
  "documentId": "document-42",
  "baseVersion": {
    "generation": 3,
    "revision": 28
  },
  "instruction": "把选中的 cat 改成 fox",
  "allowedOperations": ["replace_text", "format_selection", "insert_math"],
  "contextScope": "surrounding",
  "conversation": {
    "exchanges": [
      {
        "instruction": "把用语改得更正式",
        "response": "已将选中内容改为正式法律用语",
        "outcome": "accepted"
      }
    ],
    "truncated": false
  },
  "context": {
    "selection": {
      "kind": "text",
      "range": {
        "sourceKey": "text-17",
        "from": 4,
        "to": 7,
        "expectedText": "cat"
      }
    },
    "focusNode": {
      "sourceKey": "paragraph-4",
      "kind": "element",
      "tagName": "p",
      "html": "<p>The cat is fast.</p>"
    },
    "budget": {
      "maxContentCharacters": 32000,
      "usedContentCharacters": 23,
      "truncated": false,
      "omittedNearbyNodeCount": 0,
      "truncatedSourceKeys": []
    }
  }
}
```

## Proposal

```json
{
  "protocolVersion": "lunar-ai-edit/v1",
  "offsetUnit": "utf16-code-unit",
  "requestId": "request-103",
  "proposalId": "proposal-203",
  "baseVersion": {
    "generation": 3,
    "revision": 28
  },
  "summary": "将 cat 替换为 fox",
  "operations": [
    {
      "operationId": "operation-1",
      "type": "replace_text",
      "target": {
        "sourceKey": "text-17",
        "from": 4,
        "to": 7,
        "expectedText": "cat"
      },
      "value": "fox"
    }
  ]
}
```

## 安全 inline 格式

模型只选择语义标签；可信 target 由 Orchestrator 从当前单文本选区复制：

```json
{
  "operationId": "operation-format-1",
  "type": "format_selection",
  "target": {
    "sourceKey": "text-17",
    "from": 4,
    "to": 7,
    "expectedText": "cat"
  },
  "addTags": ["b", "i"],
  "removeTags": ["u"]
}
```

接受后编辑器对 `cat` 移除 `<u>` 并创建 `<b><i>cat</i></b>`，而不是把 Markdown 或 HTML 字符串写入正文。同标签添加具有幂等性；局部移除只解包选中分支，选区左右和未指定格式继续保留。deprecated `wrap_selection { tagName }` 仍按 `format_selection { addTags: [tagName], removeTags: [] }` 编译，供旧 proposal 过渡。

## P2：同段跨 inline 选区

例如用户在下面 HTML 中选中可见文本 `pha Be`：

```html
<p>Alpha <b>Beta</b> Omega</p>
```

编辑器发送的选区不是一个虚构的大 offset，而是“一个 SourceUnit + 有序源码 ranges + 可见文本”：

```json
{
  "kind": "multi_text",
  "target": {
    "sourceUnitKey": "paragraph-1",
    "ranges": [
      { "sourceKey": "text-alpha", "from": 2, "to": 6, "expectedText": "pha " },
      { "sourceKey": "text-beta", "from": 0, "to": 2, "expectedText": "Be" }
    ],
    "expectedText": "pha Be"
  }
}
```

Orchestrator 把模型返回的纯文本包装为：

```json
{
  "operationId": "operation-2",
  "type": "replace_selection",
  "target": {
    "sourceUnitKey": "paragraph-1",
    "ranges": [
      { "sourceKey": "text-alpha", "from": 2, "to": 6, "expectedText": "pha " },
      { "sourceKey": "text-beta", "from": 0, "to": 2, "expectedText": "Be" }
    ],
    "expectedText": "pha Be"
  },
  "value": "X"
}
```

模型仍然看不到也不能生成 `sourceKey`、offset 或版本号；这些可信坐标由服务从已校验请求原样复制。接受后得到的可见文本是 `AlXta Omega`，编辑器通过 SourceUnit compiler 局部规范化该 `<p>`，未编辑 SourceUnit 保持原始 HTML。

## P3：同父级跨段落选区

下面的可见选区从第一个段落的 `START` 开始，到第二个段落的 `END` 结束：

```html
<section id="scope">
  <p id="first">Alpha START</p>
  <p id="second">END Omega</p>
  <p id="keep">Keep</p>
</section>
```

编辑器发送的是共同父级、完整 SourceUnit 顺序、两个源码边界和 PM 可见文本：

```json
{
  "kind": "multi_block_text",
  "target": {
    "parentSourceKey": "section-source-key",
    "sourceUnitKeys": ["first-source-key", "second-source-key"],
    "start": {
      "sourceKey": "first-text-key",
      "from": 6,
      "to": 11,
      "expectedText": "START"
    },
    "end": {
      "sourceKey": "second-text-key",
      "from": 0,
      "to": 3,
      "expectedText": "END"
    },
    "expectedText": "START\nEND"
  }
}
```

Orchestrator 只让模型生成 `Summary`，再复制请求中的可信 target，形成唯一 operation：

```json
{
  "operationId": "operation-3",
  "type": "replace_block_range",
  "target": {
    "parentSourceKey": "section-source-key",
    "sourceUnitKeys": ["first-source-key", "second-source-key"],
    "start": {
      "sourceKey": "first-text-key",
      "from": 6,
      "to": 11,
      "expectedText": "START"
    },
    "end": {
      "sourceKey": "second-text-key",
      "from": 0,
      "to": 3,
      "expectedText": "END"
    },
    "expectedText": "START\nEND"
  },
  "value": "Summary"
}
```

接受时，编辑器再次确认版本、共同父级、SourceUnit 顺序、首尾源码切片和 `textBetween(pmFrom, pmTo, '\n', '')`。随后先产生普通 PM `insertText` transaction，再交给 stable-parent structural compiler 生成可逆 `SourceMutationStep`。结果为：

```html
<section id="scope">
  <p id="first">Alpha Summary Omega</p>
  <p id="keep">Keep</p>
</section>
```

当前明确拒绝不同父容器、跨列表层级、表格单元格、非连续 block、带换行 replacement，以及模型生成任意 HTML/ProseMirror 结构。

## P4：无选区智能全文定位

光标状态不再构造一个假的零长度文字替换，而是发送 `selection:none`。当读取范围是 `full-document` 时，context builder 按源码顺序加入可精确映射的候选：

```json
{
  "selection": { "kind": "none" },
  "editCandidates": [
    {
      "candidateId": "candidate-17",
      "tagName": "p",
      "text": "Beta has a long explanation.",
      "blockText": "Definition: Beta has a long explanation.",
      "target": {
        "sourceKey": "text-42",
        "from": 0,
        "to": 28,
        "expectedText": "Beta has a long explanation."
      }
    }
  ],
  "editCandidatesTruncated": false
}
```

Orchestrator 发给模型前删除每个 candidate 的 `target`。模型只返回：

```json
{
  "kind": "replace_candidate",
  "candidateId": "candidate-17",
  "replacementText": "Beta is explained briefly.",
  "summary": "精简 Beta 的定义"
}
```

服务端只在 candidateId 能从当前请求唯一解析时，复制已有 target 生成普通 `replace_text` proposal。未知 candidate、模式不匹配、no-op 和歧义都退化为普通消息，不产生 proposal。编辑器仍按现有版本、expectedText、SourceMap、Preview 和 Accept 链路做最终校验。

## P5：全文全部替换

当用户没有非空选区，并明确要求替换全文每一处精确文本时，模型可以返回内部语义结果：

```json
{
  "kind": "replace_all_text",
  "matchText": "prepared by",
  "replacementText": "issued by",
  "summary": "替换全文中的 prepared by"
}
```

这里的“明确要求”包括无选区时普通的直接字面量替换，例如“把 prepared by 改成 issued by”；产品语义默认作用于全文所有精确匹配，不要求用户必须额外写“全部”。上下文改写、删除或明确指定某一位置的修改仍使用单 candidate。

这不是公开编辑协议的新 operation。Orchestrator 只在 `full-document` 候选完整且未裁剪时，使用 UTF-16、区分大小写的字面量匹配扫描每个 exact candidate，并从候选已有 target 推导每处 source range。1 到 100 个不重叠匹配会生成同一个 proposal 中的多个 `replace_text`。模型不接触 sourceKey、offset、requestId 或版本；0 个匹配、候选裁剪、no-op、重叠、超限和非空选区都会拒绝生成批量 proposal。

编辑器沿用已有多 operation 编译链路：先验证全部 target，再按源码位置从后向前编译，最终只提交一个 `SourceMutationBatch`/`SourceMutationStep`。Preview 逐处显示 diff，Accept、Reject、stale 和 Undo/Redo 均作用于整批修改。

## 全文摘要：`semantic-blocks/v1`

摘要使用独立的只读上下文，不复用用于精确编辑定位的 `editCandidates`：

```json
{
  "selection": { "kind": "none" },
  "documentStructure": {
    "version": "semantic-blocks/v1",
    "blocks": [
      { "blockId": "block-1", "kind": "heading", "tagName": "h1", "text": "Background", "level": 1, "sectionPath": [] },
      { "blockId": "block-2", "kind": "paragraph", "tagName": "p", "text": "The dispute concerns ...", "sectionPath": ["block-1"] },
      { "blockId": "block-3", "kind": "list", "tagName": "ul", "sectionPath": ["block-1"], "ordered": false, "depth": 1 },
      { "blockId": "block-4", "kind": "list-item", "tagName": "li", "text": "First issue", "parentId": "block-3", "sectionPath": ["block-1"], "ordered": false, "depth": 1, "ordinal": 1 }
    ],
    "truncated": false
  }
}
```

`blockId`、`parentId` 和 `sectionPath` 只表达本次请求内的语义关系，不是 SourceMap
定位符，也不能进入模型结果。结构文本与公式 LaTeX 在每次请求中共用 100K 字符预算，
语义块最多 5000 个。完整文档超出单次预算时，App 使用检索目录仅做有序分组，再由
编辑器依据同一 `baseVersion` 重建每组语义结构；它不把 Top-K 检索命中当作全文。
Map 阶段最多 64 组、初始目标为每组约 60K 正文字符；重建结构后还会对真实模型用户
Prompt 执行 90K 预检并自动拆分。App 最多并发处理 3 组，将结果写回原始索引后才按
阅读顺序 Reduce；任一请求失败会取消同批未完成请求。进度区显示完成块数，并从首个
模型请求发出后持续显示包含排队、网络与模型响应等待的墙钟耗时。任一最小组仍超限、
裁剪、缺组或乱序时拒绝 Reduce，不会静默总结半篇文档。

## P6：大文档混合检索

`createAiRetrievalCatalog` 不受 prompt 的 5000 candidate/100000 character
预算影响，按可映射 block 聚合检索文本和 request-local candidate IDs。页面仅在
完整候选超过 5000 项或 100000 字符上限时调用独立 retrieval index/search API：Qdrant dense 与
BM25+ lexical 结果通过 RRF 融合，返回 Top-K chunkId。

页面随后以 `retrievedChunkIds + retrievalBaseVersion` 再次调用
`getAiContext`。编辑器从当前 SourceDocument 重建 exact candidates，并在版本不一致、
chunk 不存在或 source 未同步时 fail closed。检索子集始终设置
`editCandidatesTruncated=true`，因此 P5 的全文替换不能在局部 Top-K 上误执行。

## 模块职责

| 文件 | 职责 |
| --- | --- |
| `protocol.ts` | 请求、上下文、proposal、operation 和 rejection 的 TypeScript 契约 |
| `context-builder.ts` | 把当前 PM 选区通过 SourceMap 转成带版本的 AI 上下文快照，并为摘要生成无源码坐标的 `semantic-blocks/v1` 阅读结构 |
| `proposal-compiler.ts` | 校验并把 proposal 原子编译成 SourceMutationBatch 与 PM transaction |
| `preview.ts` | 生成 diff、管理 decoration，并提供显示、接受、拒绝和 stale 生命周期 |
| `proposal-schema.ts` | 后端配置 AI structured output 时使用的 JSON Schema |
| `proposal-validator.ts` | 前端接收未知 JSON 后的严格运行时解析和跨字段校验 |
| `index.ts` | 公共导出入口 |

## 应用前必须完成的校验

`parseAiEditProposal` 只负责检查 wire payload。后续 command compiler 仍必须校验：

- proposal 的 `requestId` 是否属于当前请求；
- `generation/revision` 是否仍可应用或安全 rebase；
- sourceKey 是否存在且指向 SourceTextNode；
- 当前 SourceTextNode 的目标范围是否仍等于 expectedText；
- 用户是否确认应用 proposal；
- operation 是否能编译成原子的 SourceMutationBatch 和 ProseMirror transaction。

## 从编辑器创建请求上下文

```ts
const result = createAiEditorContext(editorView.state, {
  nearbySiblingCount: 1,
  includeOutline: true,
  maxOutlineItems: 100,
  maxContentCharacters: 32000,
  includeDocumentEditCandidates: true,
  maxDocumentEditCandidates: 5000,
});

if (!result.ok) {
  // 显示明确原因，不向 AI 发送不精确或过期的上下文。
  console.warn(result.code, result.message);
} else {
  const { baseVersion, context } = result.value;
}
```

摘要专用调用改为设置 `includeDocumentStructure: true` 和
`maxDocumentStructureBlocks: 5000`，并关闭 outline、文本候选与公式编辑候选，避免把
同一个段落按多个 inline target 重复发送。

提取规则：

- 单个 SourceTextNode 内的普通选区生成 `kind: "text"`；
- 同一个段落式 SourceUnit 内、跨两个或更多 SourceTextNode 的连续选区生成 `kind: "multi_text"`；
- 同一直接父级下、跨两个或更多连续 `p`/`h1`–`h6`，或连续 `li` 的可见选区生成 `kind: "multi_block_text"`；
- 普通光标（包括空文本块）生成 `kind: "none"`，但仍保留最近 focusNode；只有真正的 NodeSelection 生成 `kind: "node"`；
- focusNode 是选区最近的、可映射到 ProseMirror block 的 Source 元素；
- ancestors 按从外到内排列，只包含结构和属性，不携带整个祖先 HTML；
- nearbyNodes 默认取 focusNode 前后各一个有效兄弟节点；
- outline 默认不生成，开启后只收集 `h1` 到 `h6`，并受 maxOutlineItems 限制；
- editCandidates 默认不生成；开启后按 SourceDocument 阅读顺序收集 exact SourceMap 文本区间，最多 5000 个。预算先保留完整候选文本索引，再用剩余空间补充可选 blockText；blockText 不得导致后续 exact candidate 丢失；
- documentStructure 默认不生成；开启后按阅读顺序聚合唯一可见语义块，并补充安全的容器层级、标题路径、列表、表格和公式元数据。它不携带 `sourceKey`、offset、`expectedText` 或任意 HTML；
- focusNode、nearbyNodes 的 `text/html` 和 outline 标题共享 `maxContentCharacters` 预算；
- `budget` 会回传实际使用量、是否裁剪、被省略的附近节点数和发生裁剪的 sourceKey；
- 精确选区的 `expectedText` 不计入可选内容预算，因为它必须完整参与 proposal 安全校验；
- `multi_text` 的首尾必须 exact，内部允许跨 PM inline node 结构位置和浏览器归一化空白；无法确定源码顺序或超过 100 个 SourceTextNode 时返回失败结果；
- `multi_block_text` 的首尾也必须 exact，中间 block 由 SourceDocument 直接子节点顺序确定；不同父级、类型不匹配的中间节点、跨列表层级或超过 100 个 SourceUnit 时返回失败结果。

## 上下文范围和多轮语义

应用层通过 `contextScope` 声明本轮读取范围：

| 值 | 当前页面行为 |
| --- | --- |
| `focused-block` | 当前选区所在 block，不带兄弟节点或大纲 |
| `surrounding` | 当前 block 加前后相邻内容 |
| `document-outline` | 相邻内容加全文 `h1` 到 `h6` 大纲 |
| `full-document` | 全文可编辑候选；页面默认的“智能全文”模式 |

`conversation.exchanges` 只保存已经完成的历史轮次。普通回复立即记录为
`message`；修改提案只有在用户确认后才记录为 `accepted` 或 `rejected`。
wire 协议仍兼容可选的 `edit.before/edit.after` 文本提示。当前接入 Core 历史的
Orchestrator 从服务端恢复有界的 instruction/response 及接受/拒绝结果，不依赖
客户端历史，也不保存可重放操作、旧 sourceKey 或 offset。
每次请求仍重新从当前编辑器提取带 `generation/revision` 的 source
上下文，因此 AI 服务无需保存另一份 SourceDocument。

## 编译并应用 Proposal

聊天界面应先展示 diff，只有用户确认后才调用：

```ts
const result = applyAiEditProposal(editorView, proposalJson, {
  requestId: activeRequestId,
});

if (result.kind === 'rejected') {
  console.warn(result.code, result.message);
}
```

如果调用方需要在 dispatch 前检查 transaction，可以使用：

```ts
const result = compileAiEditProposal(editorView.state, proposalJson, {
  requestId: activeRequestId,
});

if (result.kind === 'compiled') {
  editorView.dispatch(result.transaction);
}
```

编译过程：

1. 严格解析未知 JSON；
2. 校验 requestId、generation、revision 和同步状态；
3. 校验 sourceKey、SourceTextNode、expectedText 和 SourceMap 首尾锚点；
4. `replace_text` 将同一基础版本上的操作按 PM 位置从后向前排序，并创建一个 SourceMutationBatch；
5. `format_selection` 校验非空文本锚点、可见 PM 映射、安全标签数组和属性拆分风险；纯格式批次按基准文档位置倒序写入同一个事务，再一次性编译 SourceDocument。添加不会重复嵌套同标签，移除会拆分/解包指定祖先并保留其他格式；
6. `replace_selection` 校验 ranges 在一个 SourceUnit 中连续、有序且完整覆盖内部 SourceTextNode；
7. `replace_block_range` 校验共同父级、连续 SourceUnit、首尾源码切片和完整 PM 可见文本；
8. `set_math_latex` 校验 SourceDocument 元素标签、`data-type`、`data-display`、旧 `data-latex`，并校验 SourceMap 对应的 PM math atom；
9. `insert_math` 校验非空单文本锚点和可见 PM 映射，在锚点前/后创建带 LaTeX 的 `math_inline` 节点；
10. 在 PM transaction 中执行局部文本、受限 inline 格式变更、节点属性更新或受约束的公式节点插入；格式变更后精确恢复原文字选区，便于下一轮继续加/减格式；
11. 单节点操作投影新 SourceDocument；inline 格式、跨 inline、公式属性和公式插入操作交给 SourceUnit compiler；跨段操作交给 stable-parent structural compiler；三条路径都做投影一致性断言；
12. 附加带正反 mutation/SourceMap 的 SourceMutationStep；
13. dispatch 后 Undo/Redo 会同时恢复 PM 与 SourceDocument。

安全 inline 格式和 P2 跨 inline 操作只规范化一个 SourceUnit。P3 跨块操作只重建稳定共同父级下的受影响连续子树，不重投影整份文档。同一 `ul/ol` 下连续 `li` 已支持；除白名单 inline 标签外，跨列表层级、表格、生成多个 block 和任意结构创建仍未开放给 AI。

## 预览生命周期

```text
proposal
   ↓ previewAiEditProposal
active preview（只显示 decoration，不修改文档）
   ├─ acceptAiEditPreview → 针对当前 state 重新编译 → dispatch
   ├─ rejectAiEditPreview → 清除 decoration
   └─ 用户先修改文档 → stale preview → 清除 decoration，accept 返回 stale rejection
```

替换预览使用两种 decoration：

- 原内容：红色删除态；
- 新内容：绿色、不可编辑的 widget。

`format_selection` 不删除或复制文字。`addTags` 使用绿色的目标格式预览；`removeTags` 使用橙色“移除格式”提示（特别是祖先 `u`/`s` 无法由后代 CSS 准确抵消）；混合操作同时展示两组标签。

它们不属于 ProseMirror 文档，也不会进入 SourceDocument 或导出 HTML。

Web Component 已提供以下方法和事件：

```ts
const contextResult = await lunarEditor.getAiContext({
  nearbySiblingCount: 1,
  includeOutline: true,
});

const previewResult = await lunarEditor.previewAiEditProposal(
  proposalJson,
  requestId,
);

const preview = await lunarEditor.getAiEditPreview();
const accepted = await lunarEditor.acceptAiEditPreview();
const discarded = await lunarEditor.rejectAiEditPreview();

lunarEditor.addEventListener('aiEditPreviewChange', (event) => {
  console.log(event.detail.preview, event.detail.stale);
});
```
