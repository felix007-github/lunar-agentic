# Lunar Editor SourceUnit 迁移进度

> 2026-11-03 核对：本文保留 2026-08-14 的 14 项 SourceUnit 迁移记录，不再表示
> 当前包布局或全量测试结果。基础引擎现位于 lunar-editor-core，公式/表格扩展位于
> lunar-editor-react，Review/AI/页码位于 App。当前实现见[完整数据流](../frontend/LUNAR_EDITOR_DATA_FLOW.md)，
> 当前回归、局部范围回退、Review 和父索引优化见[性能说明](LUNAR_SOURCE_PERFORMANCE.md)。
> 下方旧 Stencil 命令和 64 层 node overlay 均是阶段记录，不能照作当前实现。

## Goal

将 Lunar 编辑器（当时的 `wt-lunar-editor`）从字符级 SourceMap 双向编译逐步迁移为 SourceUnit 局部序列化：未编辑单元保留原始 HTML，被编辑单元按确定性 HTML 规则规范化输出。

## 迁移范围状态（历史）

| 区域 | 状态 | 完成度 | 说明 |
|---|---|---:|---|
| 设计契约 | 已确认 | 100% | 用户已接受被编辑单元的属性引号、空格和实体写法规范化。 |
| 迁移基线 | 已完成 | 100% | 当时 11 个测试套件、116 个测试、TypeScript 类型检查及 Stencil production build 通过。 |
| 段落/标题 SourceUnit | 已完成 | 100% | 单块识别、canonical subtree、邻块保真、Undo/Redo 和安全回退已通过。 |
| 容器/特殊节点归属 | 已完成 | 100% | `li`、`td`、`th`、Math atom 已迁移；review、preserved、page marker 的专用归属已验证。 |
| 字符级旧链路移除 | 已完成 | 100% | Text Compiler、projection changes 与 SourceTextPiece 生产模型均已删除。 |
| SourceMap 瘦身 | 已完成 | 100% | SourceUnit 普通输入使用惰性 position maps + subtree overlay，不再全量映射/复制 binding 数组。 |
| 性能与内存收尾 | 已完成 | 100% | `nodes` 改为有界 persistent overlay，局部映射只遍历可达子树，并建立固定规模长文档基准。 |

## Overall Progress

- 进度：14 / 14 tasks（100%）
- 进度条：`██████████████`
- 当前检查点：P6 / SU-014（性能与内存收尾）已完成；SourceUnit 迁移全部收口。

## Recovery Entry Points

迁移范围已经完成；后续问题按当前实现定位，不重新启动旧任务板：

1. 阅读数据流和性能文档，确认当前已解决项、设计保留与未解决问题。
2. `docs/archive/lunar-editor-source-unit-migration/task-board.xlsx` 只作为原阶段辅助记录。
3. 检查 `git status --short`，保护无关修改。
4. 在本仓库 `frontend` 运行 `pnpm --filter lunar-studio test:editor`；core 包内测试在
   web-components 仓库运行。类型/构建入口见[文档导航](README.md)。
5. 通用编译入口为 `web-components/packages/lunar-editor-core/src/source/`，产品 Review 入口为
   `frontend/apps/lunar-studio/src/editor/runtime/source/`，业务集成回归在 `frontend/apps/lunar-studio/src/editor/__tests__/`。

## Architecture Slice Map

```mermaid
flowchart LR
    HTML["原始 HTML"] --> SD["SourceDocument\n唯一 source 权威"]
    SD --> PM["ProseMirror\n稳定块携带 sourceKey"]
    PM --> TX["Transaction"]
    TX --> DETECT{"单个已支持 SourceUnit?"}
    DETECT -->|"是"| SERIALIZE["序列化受影响单元"]
    SERIALIZE --> REPLACE["局部替换 SourceDocument 子树"]
    REPLACE --> REBIND["局部重建映射并进入同一历史事件"]
    DETECT -->|"否"| LEGACY["现有结构/review 回退路径"]
    REBIND --> OUTPUT["新 HTML\n未编辑单元原样保留"]
    LEGACY --> OUTPUT
```

## Phase Plan

| Phase | 范围 | 退出条件 | 状态 |
|---|---|---|---|
| P0 基线与契约 | 设计决策、测试基线、进度资产 | 契约明确，基线测试通过，资产可恢复 | Done |
| P1 段落/标题 | 单个 `p` / `h1`～`h6` 内部编辑 | 整单元规范化；邻近单元字节不变；Undo/Redo 正确；回归通过 | Done |
| P2 容器单元 | `li`、`td`、`th` | 单元边界、生成 paragraph、跨单元行为通过 | Done |
| P3 特殊单元 | review、preserved block、math/page marker | 特殊节点输出与操作语义通过 | Done |
| P4 映射瘦身 | SourceUnit binding 取代字符 text spans | 普通输入不扫描/映射全量 text spans | Done |
| P5 旧链路移除 | Text Compiler、projection changes、字符级 pieces | 无生产调用，兼容测试迁移完成 | Done |
| P6 性能收尾 | history payload、mutation copy、长文档基准 | 内存与输入复杂度有可重复证据 | Done |

## Active Slice

### 已完成 P2 / SU-009：表格单元格 SourceUnit 局部规范化

- Capability：用户编辑单个 `td` / `th` 的直接文本内容时，按整个单元格局部规范化；PM 生成的容器 paragraph 不进入输出 HTML。
- Scope：`table_cell` / `table_header` SourceUnit 识别、generated paragraph 展开、嵌套内联内容、同一行相邻单元格保真、跨单元格回退、Undo/Redo。
- Non-goals：表格命令体系重写、跨行/跨表结构操作重写、review 特殊语义、SourceMap 瘦身。
- Exit criteria：
  1. 单个直接文本 `td` / `th` 编辑后，整个单元格规范化且 `table` / section / `tr` 与相邻单元格原样保留。
  2. 输出中不出现 `data-lunar-generated-container-paragraph` 或额外 `<p>`。
  3. 内联元素、NBSP、连续输入和显式 `<p>` 的最小单元选择正确。
  4. 跨单元格编辑不误判为一个 SourceUnit，并由现有结构路径安全处理或明确拒绝。
  5. HTML comment 等 source-only 内容安全回退；Undo/Redo、完整 spec、类型检查和构建通过。
- Result：全部退出条件已满足。直接内容 `td` / `th` 以单元格自身为 SourceUnit；包含显式 `<p>` 时选择更小的 paragraph；跨 cell join 进入 structural compiler 并正确合并行内单元格。
- Evidence：11 suites / 104 tests、TypeScript typecheck、Stencil production build 全部通过。

### 已完成 P3 / SU-010：特殊 SourceUnit

- 状态：已完成。
- Ownership matrix：
  - `math_block` / `math_inline`：atom 属性变化走精确 SourceUnit，直接使用单元 `sourceKey`，不采样相邻块。
  - review：accept/reject 保持 review compiler；`add` / `del` 内直接文字编辑保持字符安全回退。
  - preserved block：容器不作为大 SourceUnit；内部段落/标题继续作为最小单元。
  - page marker：不可编辑且不作为 SourceUnit；由 structural compiler 和导出清理规则保护。
- Result：MathLive `setNodeMarkup` 可局部规范化 block/inline math；review/preserved/page marker 边界均有回归证据。
- Evidence：11 suites / 110 tests、TypeScript typecheck、Stencil production build 全部通过。

### 已完成 P4 / SU-011：SourceMap 瘦身

- 状态：已完成。
- Contract：基础 `elements/textSpans` 保持结构共享；每次 SourceUnit 编辑只追加位置变化三元组和受影响子树 overlay；条目记录 `positionRevision`，查询时按需解析。
- Compatibility：源码范围回退、复杂 structural transaction 和诊断需要完整绝对坐标时统一物化；物化后清空 pending maps/overlays。
- Memory bound：累计 64 个 subtree overlay 时自动物化压平，避免当前 SourceMap 的增量链无界增长。
- Result：240 段测试确认远端 span/element 与基础数组保持同一引用且解析坐标正确；后续远端 SourceUnit 编辑、source-only comment 回退和 65 次连续输入全部通过。
- Evidence：11 suites / 114 tests、TypeScript typecheck、Stencil production build 全部通过。

### 已完成 P5 / SU-012：移除 Text Compiler 与 projection changes

- 状态：已完成。
- Contract：所有 `SourceMutationStep` 必须携带正向和反向 replacement SourceMap；插件只采用该 map，不再根据 `projectionChanges` 维护第二套局部映射状态。
- Fallback：无法归属 SourceUnit 的单个纯文本 ReplaceStep 进入 `Source Range Fallback`；只修改一个 exact SourceTextNode，完整重投影并要求 `projection.doc.eq(transaction.doc)`。
- Compatibility：HTML comment、review 内文字、实体邻接、折叠空白、连续输入、删空后再次输入以及 Undo/Redo 均保留；删空文本使用普通零长度 exact span 作为下一次输入锚点。
- Cleanup：`transaction-compiler.ts/spec`、`compileSourceTextTransaction`、`LunarSourceTextProjectionChange`、`applyLunarSourceTextProjectionChanges` 及 step JSON 中的 projection 字段全部删除。
- Evidence：11 suites / 114 tests、TypeScript typecheck、Stencil production build 全部通过；仓库扫描无旧 API 引用。

### 已完成 P5 / SU-013：移除 SourceTextPiece 兼容逻辑

- 状态：已完成。
- Contract：`SourceTextNode` 只保留连续 `value`、`originalValue` 与整体 `sourceRange`；未编辑节点直接复用 backing source slice，被编辑节点统一 `escapeText(value, parentTag)`。
- Mutation：`replace-text` 直接执行 `before + value + after`，inverse 只保存被替换字符串，不再携带 `replacementPieces`。
- Semantics：修改同一 TextNode 时，实体按 DOM 语义规范化（如 `&nbsp;` → U+00A0），CRLF → LF；未编辑 sibling 保持原始字节，Undo 恢复 `originalValue` 后重新命中 pristine slice，原始实体/CRLF 完整恢复。
- Cleanup：`SourceTextPiece` 类型、`pieces/originalPieces` 字段、`text-pieces.ts/spec` 和全部生产引用已删除；结构导入的新文本只保存连续值。
- Evidence：10 suites / 109 tests、TypeScript typecheck、Stencil production build 全部通过；新增长文本常量形态、实体/CRLF 规范化与精确恢复、中文单字符删除与 inverse 回归。

### 已完成 P6 / SU-014：性能与内存收尾

- 状态：已完成。
- SourceDocument：`nodes` 使用 persistent overlay；一次 mutation batch 只保存本次 set/delete 的 key，读取保持 `ReadonlyMap` 语义，连续 overlay 达到 64 层前自动压平。
- Structural Compiler：临时 projection document 只覆盖 stable parent；新 source key 只维护本批次 reserved keys，不再复制/扫描全量 key 集合。
- SourceMap：局部映射只从临时 `rootKey` 遍历可达子树，不再遍历整个 `document.nodes`；普通 SourceUnit 编辑继续共享基础 `elements/textSpans` 数组。
- History：正反 `SourceMutationStep` 共享不可变的基础 SourceDocument/SourceMap 数据，只保留 forward/inverse 和少量 overlay；Undo/Redo 的 overlay 深度同样受 64 层上限约束。
- Benchmark：新增 1000 段初始化/末段输入/Undo-Redo，以及 300 段 Source Range Fallback/结构合并的固定规模测试；除宽松耗时护栏外，还断言 node change 数、基础数组引用复用和 overlay 深度。
- Result：普通末段输入面对 2001 个 SourceNode 只产生 4 个 node changes、1 个 SourceMap overlay，并复用基础 element/text-span 数组；迁移 14 / 14 完成。
- Evidence：11 suites / 114 tests、TypeScript typecheck、Stencil production build 全部通过；详细数据见 `docs/LUNAR_SOURCE_PERFORMANCE.md`。

### 已完成 P2 / SU-008：列表项 SourceUnit 局部规范化

- Capability：用户编辑单个 `li` 的直接文本内容时，按整个列表项局部规范化；PM 生成的容器 paragraph 不进入输出 HTML。
- Scope：`list_item` SourceUnit 识别、generated paragraph 展开、嵌套内联内容、邻近列表项保真、跨项回退、Undo/Redo。
- Non-goals：`td` / `th`、跨列表项结构操作改写、review 特殊语义、SourceMap 瘦身。
- Exit criteria：
  1. 单个直接文本列表项编辑后，整个 `li` 规范化且列表容器与邻近 `li` 原样保留。
  2. 输出中不出现 `data-lunar-generated-container-paragraph` 或额外 `<p>`。
  3. 内联自定义元素、NBSP、选区和连续输入语义正确。
  4. 跨列表项编辑不误判为单个 SourceUnit，并由现有结构路径处理。
  5. HTML comment 等 source-only 内容安全回退；Undo/Redo、完整 spec、类型检查和构建通过。
- Result：全部退出条件已满足。直接内容 `li` 以列表项自身为 SourceUnit；包含显式 `<p>` 时继续选择更小的 paragraph SourceUnit；跨 `li` join 进入结构编译链路。
- Evidence：11 suites / 97 tests、TypeScript typecheck、Stencil production build 全部通过。

### 已完成 P1：单个段落/标题 SourceUnit 局部规范化

- Capability：用户在单个段落或标题中插入、删除或替换文本后，只重新序列化该 SourceUnit。
- Scope：SourceUnit 合同、Transaction 识别、局部导入/替换、同一历史事件、聚焦测试、文档。
- Non-goals：跨块结构编辑、列表项、表格单元格、review 操作、立即删除全部旧 SourceMap。
- Exit criteria：
  1. `<p data-x = '1'>A&nbsp;<b data-y='2'>Beta</b></p>` 编辑为 `Bea` 后，整个段落允许规范化。
  2. 同级未编辑段落保持原始源码字节不变。
  3. 普通段落/标题编辑不调用字符级 Text Compiler。
  4. Undo/Redo 同时恢复 PM 与 SourceDocument。
  5. 聚焦测试、完整 spec 和类型检查通过。

## 迁移阶段发现（历史）

| Finding | Evidence | Decision |
|---|---|---|
| 现有 structural compiler 已具备 stable parent、局部导入和 SourceMap 子树替换能力。 | `structural-compiler.ts` 的 `findStableParentKey`、`importStructuralChildren`、`replaceLunarSourceMapSubtree`。 | 复用局部结构能力，不另建第二套 SourceDocument。 |
| 现有 text compiler 每次输入依赖 `textSpans.filter` 和字符 offset。 | `transaction-compiler.ts`。 | P1 对支持单元优先走 SourceUnit compiler。 |
| 现有 structural import 会复用原始 element 节点，因此仍保留原始起始标签。 | `importStructuralChildren` 在属性相同时扩展 `reusable`。 | P1 增加明确 canonicalize 模式，使整个受影响单元成为 inserted/canonical subtree。 |
| 全量 SourceMap mapping 仍是后续性能瓶颈。 | `mapLunarSourceMap` 映射全部 elements/textSpans。 | P1 保留兼容，P4 用轻量 SourceUnit binding 取代。 |
| 当前 DOM 清理链路会把位于内联元素前的 NBSP 序列化成普通空格。 | 新增字符码分层测试，PM 中为 160、旧 serializer 输出为 32。 | schema serializer 在清理阶段使用无冲突 token 保护 NBSP，最终恢复为 U+00A0。 |
| canonical subtree 替换后旧文本节点可立即变成不可达。 | P1 测试确认原 `Beta` SourceTextNode 不再留在当前 `nodes` Map。 | P1 mutation 同步删除本次替换产生的不可达旧子树节点，Undo inverse 负责恢复。 |
| `li` 的 generated paragraph 没有 source identity，只是 PM schema 投影适配层。 | `wrapDirectContainerInlineContent()` 生成节点，`unwrapGeneratedContainerParagraphs()` 在序列化时展开；SU-008 测试确认输出无额外 `<p>` 和内部属性。 | 直接内容列表项向上选择 `list_item.sourceKey`；generated paragraph 不成为 SourceUnit，也不进入 SourceDocument。 |
| 容器内存在显式 `<p>` 时可以使用更小的 SourceUnit。 | SU-008 测试确认编辑显式段落只规范化该 `<p>`，`li` 包装和相邻段落原样保留。 | SourceUnit 检测继续由内向外选择第一个受支持且具有 sourceKey 的节点。 |
| 跨列表项 join 会同时命中多个 `li`。 | SU-008 边界测试中 `findChangedLunarSourceUnit()` 返回 `undefined`，随后 structural compiler 正确合并列表项。 | 不把跨单元操作强塞进局部单元编译；保持现有结构回退。 |
| `td` / `th` 与 `li` 使用相同的 generated paragraph 投影合同。 | schema 已统一包装 `li, td, th`；SU-009 测试确认单元格输出无额外 `<p>`，NBSP 与内联元素正确。 | 将 `table_cell` / `table_header` 纳入 SourceUnit，不建立表格专用序列化链路。 |
| 表格单元格中的显式 `<p>` 仍是更小的安全编辑边界。 | SU-009 测试只规范化被编辑段落，`td` 和相邻段落保留原始源码。 | 继续执行由内向外的最小 SourceUnit 选择规则。 |
| 跨单元格 join 同时命中两个 cell。 | `findChangedLunarSourceUnit()` 返回 `undefined`，structural compiler 在 `tr` stable parent 下合并并保留未受影响 cell。 | 多单元格操作不进入 SourceUnit compiler，避免部分规范化。 |
| MathLive 通过 `setNodeMarkup` 修改 atom，普通祖先解析无法稳定命中该节点。 | `math-node-view.ts` 在 atom 起始位置派发属性 transaction；SU-010 block/inline math 测试覆盖。 | SourceUnit 检测先检查 `doc.nodeAt(position)`，atom 直接以自身 sourceKey 为单元。 |
| SourceUnit 已知精确根 key 时仍使用结构边界采样会误含 atom 前后兄弟。 | block math 的 StepMap 位于节点边界。 | structural compiler 在 `canonicalizeSourceUnitKey` 存在时直接使用该 key，不再收集普通结构影响范围。 |
| Review 的直接文字编辑无法稳定归入外围 paragraph 单元。 | SU-010 测试中 `findChangedLunarSourceUnit()` 返回 `undefined`；SU-012 证明 exact range mutation + 完整投影校验可保持 review 原始标签写法。 | 不强行扩大 SourceUnit；review 操作走 review compiler，review 内文字走窄范围 Source Range Fallback。 |
| Preserved 容器和 page marker 不适合成为大粒度可编辑单元。 | preserved section 嵌套段落测试和既有 page marker 结构回归通过。 | preserved 只提供祖先边界；page marker 只由结构链路保护。 |
| 全量 `mapLunarSourceMap()` 的主要浪费是为所有未编辑 binding 创建新对象和新数组。 | 旧 `replaceLunarSourceMapSubtree()` 先 map 全图再过滤子树。 | SourceUnit 路径改用惰性 position maps 和 subtree replacement overlay。 |
| 远端绝对位置可以由小型 StepMap 三元组按需恢复。 | 240 段测试中基础数组与远端对象保持引用相等，解析位置按输入长度移动。 | 生产查询通过 `findLunarSourceElementRange()` / `getLunarSourceTextSpans()` 读取解析坐标。 |
| source-only 安全回退仍需要 exact text span。 | comment 回退测试在已有 pending map 后仍正确修改源码。 | 仅在 Source Range Fallback/复杂结构路径物化全图，普通 SourceUnit 输入不支付该成本。 |
| 增量链需要有界。 | 65 次连续输入测试触发阈值物化，HTML 和映射保持正确。 | subtree overlay 上限为 64，达到阈值后压平基础 map。 |
| `projectionChanges` 同时维护 Source offset 与 PM offset，形成第二套易漂移状态。 | 旧插件先 map 全图，再按 projection delta 删除/移动/新增 span；空文本还依赖特殊 inverse change。 | SU-012 删除该类型和应用 API；所有 SourceMutationStep 统一携带正/逆 replacement SourceMap。 |
| source-only/review 内纯文本仍不能直接扩大为 SourceUnit。 | HTML comment 不存在于 PM Doc，review wrapper 具有专用语义。 | 新 Source Range Fallback 只接收单 exact span 的纯文本 ReplaceStep，重投影全等才编译成功。 |
| 完整重投影会丢失空 Text DOM binding。 | 删除 `Beta` 后 projection 不产生零长度 text span，下一次插入无映射。 | 在 replacement SourceMap 中保留一个普通零长度 exact anchor，不恢复 projection-change 状态。 |
| SourceTextPiece 为每个实体/换行和编辑边界维护 source/inserted 片段，模型成本高于当前产品保真要求。 | 生产引用只存在于 parser、text mutation、serializer 和结构导入；SourceUnit 编辑本就规范化整个单元。 | SU-013 删除 pieces；TextNode 仅保留连续值、原始值和整体源码区间。 |
| 不使用 pieces 仍可恢复原始 HTML。 | 未编辑或 Undo 后 `value === originalValue`，serializer 可直接复用整个 `sourceRange`；实体与 CRLF 回归通过。 | 原始字节保真收敛为“未编辑节点整体切片”，不再追踪编辑文本内部每个字符的原始拼写。 |
| 单字符编辑不依赖字符级 source metadata。 | 英文/中文删除直接对逻辑字符串做区间替换，PM 映射仍由 SourceMap 提供；inverse 恢复通过。 | 保留字符级编辑能力，但移除字符级持久数据结构。 |
| `applySourceMutationBatch()` 过去为每次输入执行 `new Map(document.nodes)`。 | 1000 段文档有 2001 个 SourceNode，而末段单次输入实际只替换 4 个 key。 | `SourceDocument.nodes` 改用有界 persistent overlay，mutation batch 只记录变化 key，64 层前压平。 |
| 结构编译的局部投影仍可能遍历完整 `document.nodes`。 | 临时 projection document 只有一个 stable-parent root，但旧收集逻辑从 `nodes.values()` 扫描所有节点。 | 改为从临时 `rootKey` 深度遍历可达子树；兄弟顺序仍按 Source childKeys 保持。 |
| 用 `new Set(sourceDocument.nodes.keys())` 预留 inserted key 会在结构编辑前复制全量 key。 | key 分配器本身已检查基础 `nodes`，只需防止本批次新 key 冲突。 | reserved set 只记录本批次新增 key，不再复制已有索引。 |
| 单次毫秒数不足以成为稳定性能合同。 | Jest/jsdom 时序会受机器与并发负载影响。 | 固定规模测试同时断言 node change 数、基础数组引用共享、overlay 深度和同步正确性；耗时只保留宽松防退化阈值。 |
| 用户连续输入的普通空格会在 SourceDocument 重新投影时按原始 HTML 空白规则被折叠，整段 reconcile 还可能把光标错误映射到后续字符。 | 原始未编辑 HTML 必须继续遵循浏览器空白折叠，不能全局启用 `preserveWhitespace`；但编辑产生的 text source node 必须保留用户输入。 | 仅当 text source node 为 inserted 或 `value !== originalValue`，且所在块包含可折叠空格时，为该块启用 `preserveWhitespace: true`；PM、SourceDocument 和导出 HTML 因此保留每个普通空格。reconcile 同时改用最小 content diff，并用规范化 steps 映射 selection，确保每输入一次光标只前进一位。 |
| 直接包含文本的 `li`、`td`、`th` 会投影出没有 sourceKey 的 generated paragraph；在其末尾 Enter 后再 Backspace，刚插入的真实段落 key 已从 PM 消失，旧局部结构范围既无法定位 wrapper，又可能把 wrapper 内原文本追加回 Source。 | generated paragraph 是仅存在于 PM 的 textblock，不是 SourceDocument 节点；不能用普通 keyed child 的局部替换规则处理它。 | 当稳定容器包含 generated paragraph，且受影响的直接 source key 已不在 PM 直接子节点中时，只把范围扩大到当前稳定容器的全部直接子内容，按原 childKeys 复用节点后整体重建；普通 keyed 结构仍走原局部路径。嵌套 `UL/OL`、行内链接、尾部 Enter/Backspace 已回归。 |

## Latest Test Evidence

| Date | Command | Status | Evidence |
|---|---|---|---|
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand` | Pass | 10 suites，86 tests passed。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand` | Pass | 11 suites，91 tests passed。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit` | Pass | 11 suites，97 tests passed；新增 6 个列表项 SourceUnit 回归。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | SU-008 后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit src/__tests__/wt-lunar-editor/source/source-unit-compiler.spec.ts` | Pass | 11 suites，104 tests passed；新增 7 个表格单元格 SourceUnit 回归。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | SU-009 后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit src/__tests__/wt-lunar-editor/source/source-unit-compiler.spec.ts` | Pass | 11 suites，110 tests passed；新增 6 个特殊节点归属回归。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | SU-010 后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit src/__tests__/wt-lunar-editor/source/source-unit-compiler.spec.ts` | Pass | 11 suites，114 tests passed；新增 4 个增量 SourceMap/overlay 回归。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | SU-011 后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit` | Pass | SU-012 后 11 suites，114 tests passed；Source Range Fallback、实体、comment、空锚点、Undo/Redo 和全编辑器回归通过。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | SU-012 后 `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | SU-012 后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit src/__tests__/wt-lunar-editor/source/source-core.spec.ts` | Pass | SU-013 后 10 suites，109 tests passed；删除旧内部结构 suite 后，行为级实体/CRLF/长文本/中文删除/Undo 回归通过。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | SU-013 后 `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | SU-013 后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit` | Pass | SU-014 后 11 suites，114 tests passed；1000/300 段固定规模性能用例与全部编辑器回归通过。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | SU-014 后 `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | SU-014 后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit src/__tests__/wt-lunar-editor/source/source-unit-compiler.spec.ts` | Pass | 连续普通空格保留修复后 11 suites，115 tests passed；新增用例连续输入 4 次空格，逐次校验 PM 文本、selection 和 Source HTML。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | 连续普通空格保留修复后 `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | 连续普通空格保留修复后 Stencil production build finished。 |
| 2026-08-14 | `pnpm exec stencil test -- --spec --runInBand --forceExit src/__tests__/wt-lunar-editor/source/structural-compiler.spec.ts` | Pass | 列表 generated paragraph 修复后 11 suites，116 tests passed；嵌套 `UL/OL`、行内链接和尾部普通文本执行 Enter/Backspace 后保持同步且 HTML 无重复。 |
| 2026-08-14 | `pnpm run typecheck` | Pass | 列表 generated paragraph 修复后 `tsc -p tsconfig.json --noEmit`。 |
| 2026-08-14 | `pnpm run build:stencil` | Pass | 列表 generated paragraph 修复后 Stencil production build finished。 |

## 迁移后的风险与当前边界

| Risk | Mitigation | Status |
|---|---|---|
| 浏览器 `innerHTML` 在环境间存在细微序列化差异。 | 由 schema serializer 产生确定性 HTML，再经 parse5 构建 SourceDocument。 | Open |
| 修改单元内部的 sourceKey 变化可能影响选区和 review。 | 单元根 key 保持稳定；P1/P2 测试内联元素、选区、Undo/Redo。 | Open |
| 新旧编译路径并存可能造成双重编译。 | SourceUnit compiler 成功后立即返回；旧路径只作 unsupported 回退。 | Open |
| 源码范围回退的投影成本。 | 2026-11-03 已支持带解析上下文的 block 局部校验和增量映射；缺少可靠局部边界时仍完整校验。 | 常规局部路径已解决；完整兜底为设计保留 |
| 合成基准不能替代真实产品负载。 | 真实法律 HTML 的解析、IME、粘贴、Accept/Reject、模式切换、导出和堆占用仍需浏览器测量。Rich 历史已由 ProseMirror 按默认 depth=100 管理；待验证的是自定义 Source 历史载荷，而非补做历史淘汰机制。 | 待性能验证 |

## Update Policy

以下情况必须同步更新本文件和任务看板：任务状态变化、当前切片变化、测试新增/失败、发现新的架构约束、出现 blocker、进度百分比变化。只有满足切片退出条件并记录测试证据后才能标记为 Done。
