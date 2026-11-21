# Lunar AI 编辑能力清单

状态：Canonical · 当前实现基线 · 2026-11-18

后端统一为 Python / FastAPI / uv 的 Orchestrator，默认端口 8001；原 Node 服务目录
已删除。运行配置见 [Orchestrator README](../services/lunar-api/src/lunar_api/studio/README.md)。

本文档是 Lunar AI 编辑器“当前能做什么、不能做什么”的唯一总入口。新增、收窄或删除能力时，必须先更新这里；各 RFC、Progress、组件 README 和 Service README 不再分别维护另一份完整能力清单。

前端业务协议、提案和摘要模板位于 `frontend/src/modules/studio/editor/plugins/ai`，不属于
通用 core 或 React 包。core 提供基础 Source/版本/历史及扩展契约，React 包提供
通用挂载和可选公式/表格；App 显式组合。源码链路见[完整数据流](lunar-studio/EDITOR_DATA_FLOW.md)，
包与文档职责见[导航](README.md)。

## 1. 一句话架构

AI 负责把开放式用户指令归类为固定语义动作，Orchestrator 把动作绑定到编辑器提供的可信目标，Lunar 最终校验并编译为可预览、可撤销的 ProseMirror 与 SourceDocument 原子事务。

```mermaid
flowchart LR
    U["用户自然语言指令"]
    C["当前编辑器快照<br/>selection / candidates / semantic structure / version"]
    M["模型语义输出<br/>不含 source 坐标"]
    S["Orchestrator<br/>绑定可信 target"]
    P["lunar-ai-edit/v1 proposal"]
    V["Lunar 严格复验<br/>version / expected text / SourceMap"]
    R["只读 Preview"]
    A["用户 Accept"]
    T["PM Transaction + SourceMutationStep<br/>Undo / Redo 原子一致"]

    U --> C --> M --> S --> P --> V --> R --> A --> T
```

大文档检索只发生在 `C → M` 之前，用于缩小语义候选；检索结果不能直接成为编辑 target。

Consolidation 编辑器顶部工具栏不经过模型：加粗、斜体、下划线、删除线、上标和下标直接解析当前
`text`/同段 `multi_text` 的 exact SourceMap ranges，并与 AI `format_selection`
共用行内格式变换器和 Source compiler。混合选区只补齐缺失格式，上标/下标互斥，
一次点击对应一个原子 Undo/Redo 事件；跨段、代码块或非精确映射选区禁用按钮。

## 2. 用户能力目录

| 能力 | 用户/编辑器前提 | 模型语义输出 | 最终 wire operation | 当前支持边界 |
|---|---|---|---|---|
| 删除、插入、替换或移动完整文档块 | 编辑器提供带顺序、父子关系和选择参照的 `nodeCandidates` | `edit_node`，只返回候选 ID 与结构化内容 | `edit_node` | 共用节点身份校验与 Source structural compiler；六种 action 覆盖删除、前后插入、替换、前后移动；一次一个结构目标，须经预览和接受；不开放表格行列拓扑修改 |
| 修改或删除一段普通选中文字 | 一个非空 `selection.kind: text` | `replace_selection` | `edit_node` | `AiNodeAnchor`；移动另有 destination | 删除/移动无新内容；插入/替换为受限内容树 | 必须是唯一 operation | 通用节点执行器 + structural compiler |
| `replace_text` | 目标必须位于一个可精确映射的 SourceTextNode；空 replacement 表示删除 |
| 为选中文字添加或移除常用行内格式 | 一个非空 `selection.kind: text` | `format_selection` | `format_selection` | 一次可通过 `addTags`/`removeTags` 组合变更多个安全标签；只允许 `b`、`i`、`u`、`s`、`mark`、`code`、`sup`、`sub`，不能生成 HTML 或属性 |
| 修改同段跨 inline 选区 | `selection.kind: multi_text` | `replace_selection` | `replace_selection` | 只能位于一个可规范化 SourceUnit；保留选区外 inline 结构 |
| 合并修改连续段落/标题/同级列表项 | `selection.kind: multi_block_text` | `replace_selection` | `replace_block_range` | 共同直接父级、连续 `p`/`h1`–`h6` 或同一 `ul/ol` 下连续 `li`；输出只能是一段无 CR/LF 文本 |
| 无选区定位并修改一处文字 | `selection.kind: none`，存在可信全文候选 | `replace_candidate` | `replace_text` | 模型只选择 request-local candidateId；歧义或目标缺失时返回消息 |
| 修改所选节点内的可信文本或公式 | 非公式 `selection.kind: node`，存在该节点内的完整候选 | `replace_candidate` / `set_math_candidate` / `edit_batch` | 文本/公式操作，或纯 `format_selection` 批次 | 只能绑定所选节点内列出的候选；拒绝裁剪、重复、重叠和任意属性/HTML 修改；显式结构请求另走 `edit_node` |
| 无选区批量格式化多个完整候选 | `selection.kind: none`，至少两个独立可信全文候选 | `edit_batch.format_candidate` | 多个 `format_selection` | 只格式化每个候选的完整 `editableText`；纯格式批次原子执行，不能与替换或公式修改混批 |
| 全文精确替换 X → Y | 无选区、`full-document` | `replace_all_text` | 1–100 个 `replace_text` | 区分大小写的精确字面匹配；候选不完整时先走 `literal-resolution` 二阶段，禁止部分完成 |
| 全文精确格式化 X 或包含 X 的文本块 | 无选区，或 AI 作用域预处理将指令判定为全文；`full-document` | `format_all_text` + `targetScope` | 1–100 个 `format_selection` | `matches` 只格式化每个区分大小写的精确字面匹配；`containing-blocks` 格式化包含它的完整段落/标题/列表项文本；两者候选不完整时都先走 `literal-format-resolution` 二阶段，禁止部分完成 |
| 修改已有公式 | 公式 NodeSelection，或选区/全文中的公式候选 | `set_math_latex` / `set_math_candidate` | `set_math_latex` | 只更新一个可信 math node 的 delimiter-free LaTeX，保留 inline/block 类型 |
| 在选中文字前/后插入公式 | 一个非空 `selection.kind: text` | `insert_math` | `insert_math` | 只允许 `before`/`after`，只创建一个 `math_inline`；选中文字保持不变 |
| 生成或更新文首全文摘要 | 点击“生成全文摘要”；小文档单次处理，大文档按阅读顺序执行 Map-Reduce | `document_summary`（`overview`、`keyPoints`） | `upsert_summary` | 摘要请求不发送 edit candidate、source target 或原始 HTML。每次模型请求最多 100K 字符；大文档先按约 60K 正文字符组成语义块组，再按实际序列化后的模型用户 Prompt 进行 90K 预检和自动二次拆分，最多 64 组。Map 阶段最多并发处理 3 组，结果仍按原始顺序归并；任一组失败会取消同批请求。界面显示完成块数、进度条以及从首个模型请求开始的实际等待时间；兼容 JSON 外包裹文本、缺少展示字段、`key_points` 和英文标题/项目符号结果，无效结果自动修复一次。Preview 与接受结果共用 `document-summary-v1` 模板，旧摘要不会再次进入全文上下文 |
| 无选区组合修改多处已定位内容 | 无选区，至少两个独立可信候选 | `edit_batch` | `replace_text` 与 `set_math_latex` 的原子组合，或纯 `format_selection` 批次 | 任一候选失效、重复、重叠或 no-op 时整批拒绝；格式操作不能与其他类型混批 |
| 大文档中跨语言查找相关内容 | 无选区，文档超过直接上下文预算 | 检索后继续使用上述语义输出 | 不新增 edit operation | 完整 chunk catalog → BGE-M3/Qdrant dense + BM25+ → RRF → opaque chunkId → 浏览器重建当前 exact candidates；索引上传过程通过 SSE 显示，重复文本复用持久化向量缓存 |
| 普通聊天、无法安全定位或无需修改 | 任意上下文 | `message`；兼容 Gateway 直接返回的有界纯文本或缺少 `kind` 的 message-only JSON | 无 | 聊天文字支持 Markdown/公式展示和 SSE 增量显示；不生成空 proposal，不修改文档；编辑 JSON 仍须通过完整严格 Schema |
| 按文档恢复聊天和编辑结果 | 审核案例接入 history adapter | 服务端恢复有界已完成历史 | 无 | Core 持久化消息及接受/拒绝/停止状态，前端 Redux 按 documentId 缓存；历史不保存可重放操作，未确认/失败/停止记录不进入模型上下文 |

“模型语义输出”是 Orchestrator 内部的严格 JSON，不是编辑器可以直接执行的命令。只有“最终 wire operation”进入 `lunar-ai-edit/v1` proposal。

### 通用结构操作层

自然语言场景不增加独立命令。`node-operations.ts` 构建当前选区附近的有序节点目录，
模型通过节点 ID、类型、预览文字、父子关系与 selected 标记理解目标；Orchestrator
只将请求中存在的候选 ID 绑定回 sourceKey/parentSourceKey/tagName，模型不生成源码坐标。
文字选区可作为“上方/下方/前后节点”的参照，不改变原有文字编辑的硬选区权限。
这里的前后是文档阅读顺序，不是屏幕视觉坐标。

目录最多 128 项，每项文字预览最多 160 字符，总预览预算最多 20000 字符，并计入
上下文总预算。截断会明确标记；无法唯一定位时应询问目标，不得声称完成全文/最后节点
或多目标的部分操作。当前不提供跨全文的结构检索和一批多个结构目标。

`edit_node` 的 action 为 `delete`、`insert_before`、`insert_after`、`replace`、
`move_before`、`move_after`。插入/替换使用纯数据内容树：段落、标题、引用、列表和规则表格；
不接受原始 HTML、任意属性或脚本。内容最多 20 个根块、256 个节点、6 层深度、
20000 个 UTF-16 文本单位；表格必须为无合并单元格的矩形网格。新内容由编辑器生成
source 身份，复用旧节点的移动通过同一结构事务提交。

`node-compiler.ts` 统一检查版本、父节点和类型、精确 SourceMap 映射、Schema 容纳规则、
移入自身/后代的冲突，并复用组件库的结构编译器生成 SourceMutationStep。
整表与普通块共用删除/移动逻辑；行列合并、拆分、增删与单元格内部结构编辑仍归表格
扩展的领域规则，当前没有通过通用接口开放。内容格式化仍复用既有行内格式操作。

## 3. 固定 operation 清单

| Operation | 可信 target | Value | 批次规则 | 编译路径 |
|---|---|---|---|---|
| `replace_text` | `AiTextRangeAnchor` | 普通文本，可为空 | 可与互不重叠的 `replace_text` / `set_math_latex` 组成原子批次 | 精确 SourceMutationBatch + PM 文本事务 + 投影一致性检查 |
| `format_selection` | 非空 `AiTextRangeAnchor` | 互斥且各自唯一的安全 inline `addTags`/`removeTags`，合计至少一项；不能同时添加 `sup`/`sub` | 可由多个互不重叠的同类 operation 组成纯格式批次；不能与其他类型混批 | 按请求添加/移除对应 inline 标签并由 SourceUnit compiler 原子写回 HTML |
| `wrap_selection`（deprecated） | 非空 `AiTextRangeAnchor` | 单个安全 inline `tagName` | 必须是唯一 operation | 仅用于旧 v1 客户端兼容；新客户端不广告，服务端只把“添加一个标签且不移除”下转换为此别名 |
| `replace_selection` | `AiMultiTextRangeAnchor` | 普通文本，可为空 | 必须是唯一 operation | SourceUnit compiler |
| `replace_block_range` | `AiMultiBlockTextRangeAnchor` | 无 CR/LF 的单段文本 | 必须是唯一 operation | stable-parent structural compiler |
| `set_math_latex` | `AiMathNodeAnchor` | delimiter-free LaTeX，可为空 | 可与非重叠文本/公式更新组成原子批次 | SourceUnit compiler 更新现有 math atom |
| `insert_math` | 文本 `anchor` + `before/after` + `display:inline` | 非空 delimiter-free LaTeX | 必须是唯一 operation | SourceUnit compiler 创建新 `math_inline` atom |
| `upsert_summary` | 当前 `baseVersion` 上的文首或唯一 `section[data-content-type="ai-summary"]` | 固定 schema 的 `title`、`overview`、1–12 个 `keyPoints`；不含 HTML | 必须是唯一 operation | 编辑器确定性转义并渲染 `document-summary-v1`，再由 structural compiler 原子写回 |

所有 target 都相对于同一个 `baseVersion`，不会因为前一条 operation 的执行而改变后一条 operation 的坐标。

## 4. Selection 与权限矩阵

以下文字/公式权限保持原样。另有 `nodeCandidates` 的非 `math` 请求可广告 `edit_node`，
仅用于用户明确要求的整块结构操作；原选区可作为相对目标参照，不将普通文字删除升级为删除父节点。

| Selection | 可生成的修改 | 明确拒绝 |
|---|---|---|
| `text` | 默认只生成 `replace_text`、`format_selection`、`insert_math`；选区内已有公式候选可 `set_math_latex`。App 先让 AI 根据当前指令和对话语义判断 `selection/document`；判定为全文时只读重建为 `selection:none` 后按全文规则处理 | AI 未判定为全文时的全文候选修改、批量替换、跨选区修改 |
| `multi_text` | `replace_selection`；选区内已有公式候选可 `set_math_latex` | `insert_math`、跨段结构生成 |
| `multi_block_text` | `replace_block_range`；选区内已有公式候选可 `set_math_latex` | `insert_math`、多段输出、不同父容器修改 |
| `math` | `set_math_latex` | 文本或其他公式修改 |
| `none` | 候选 `replace_text`、候选纯格式批次、全文字面替换、全文字面格式化、公式候选更新、受约束 `edit_batch`；完整语义结构或完整的有序 Map-Reduce 分块可 `upsert_summary`；必要时先走 P6 检索 | 模型自造 target、无候选猜测；摘要禁止使用 Top-K 检索片段冒充全文 |
| 非公式 `node` | 所选节点内可信候选的 `replace_text`、`set_math_latex`，或纯 `format_selection` 批次 | 所选节点外修改、候选不完整时部分编辑、未提供候选的节点、任意属性或原始 HTML 修改 |

## 5. 不可突破的安全约束

1. SourceDocument 是唯一源码权威；Orchestrator 不保存或维护第二份源码。
2. 模型看不到也不能返回 `sourceKey`、offset、requestId、document version 或任意 HTML target；行内格式只能选择服务端白名单中的语义标签。
3. 文字/公式编辑的当前非空选区默认是硬边界。App 先发起独立的 `scope-resolution` AI 请求：无需文档的非编辑问题可直接返回 `message`，文档流程只返回 `selection/document` 判断，不生成编辑；只有判定为 `document` 时，App 才能在不改变实际 UI 选区的情况下重建 `selection:none` 正式请求。正式文字编辑模型仍不能越过请求中的 selection。明确的整块结构请求通过独立的 `nodeCandidates` 权限选择目标，不能自行扩展候选。
4. proposal 始终是不可信输入。Lunar 在 Preview 和 Accept 时都重新校验 request、版本、expected text、source tree 与 SourceMap。
5. Preview 是惰性的，只显示 decoration；只有用户 Accept 才 dispatch。摘要 Preview 使用和最终 HTML 相同的固定模板结构与样式，不使用通用绿色纯文本插入外观。
6. 一个 proposal 原子成功或原子失败，不允许只应用其中一部分。
7. Accept 后 PM 与 SourceDocument 共用同一历史事件；Undo/Redo 必须同时恢复。
8. stale、歧义、候选裁剪、不支持的结构、no-op 或投影不一致一律 fail closed。

## 6. 当前明确不支持

- AI 直接生成原始 HTML、任意属性（包括链接目标）或未知自定义节点；`edit_node` 只允许受限内容树，既有格式和摘要模板继续按各自规则处理。
- 按实际模型 Prompt 大小拆分后需要超过 64 个 Map 分块、单个最小语义分块仍超过 90K 预检预算，或全部中间摘要超过 100K Reduce 预算的全文摘要；系统会明确拒绝，不会使用 Top-K 检索片段生成不完整摘要。
- AI 插入块公式、在无选区光标处插入公式，或相对跨 inline/跨段选区插入公式。
- 同一 proposal 中多个结构目标或结构/文字混批；跨任意范围的结构替换；表格行列拓扑修改及合并单元格。
- 正则、模糊、忽略大小写或语言学变体的全文替换或全文格式化。
- 单 proposal 超过 100 个 operation，或候选不完整时声称已完成全文修改。
- 绕过 Preview 直接执行、模型决定 source 坐标、部分接受一个原子 proposal。
- 持久化后台任务队列、上传会话在服务重启后的恢复，以及自动 Qdrant/向量缓存 TTL 清理。聊天历史和文本向量缓存已经持久化；文本变化后的索引仍写入完整新版本，不是按 Source operation 增量更新。

## 7. 实现入口

| 层 | 责任 | 主要入口 |
|---|---|---|
| Editor context | 从当前 SourceDocument/SourceMap 构建选区、候选与检索目录 | [`context-builder.ts`](../frontend/src/modules/studio/editor/plugins/ai/context-builder.ts) |
| App frontend protocol | wire types、JSON Schema 与不可信 proposal validator | [`protocol.ts`](../frontend/src/modules/studio/editor/plugins/ai/protocol.ts)、[`proposal-validator.ts`](../frontend/src/modules/studio/editor/plugins/ai/proposal-validator.ts) |
| Orchestrator protocol | 公共 JSON Schema 的打包副本与 Python 关系边界 | [`contracts/`](../services/lunar-api/src/lunar_api/studio/schemas/contracts)、[`contracts.py`](../services/lunar-api/src/lunar_api/studio/schemas/contracts.py) |
| Model semantics | 允许模型表达的固定语义输出与 prompt | [`model_output.json`](../services/lunar-api/src/lunar_api/studio/schemas/contracts/model_output.json)、[`prompts.py`](../services/lunar-api/src/lunar_api/studio/services/gateway/prompts.py)、[`prompts.json`](../services/lunar-api/src/lunar_api/studio/services/gateway/prompts.json) |
| Trusted resolution | 将 candidate/selection 绑定为服务端可信 proposal | [`provider.py`](../services/lunar-api/src/lunar_api/studio/services/gateway/provider.py)、[`operations.py`](../services/lunar-api/src/lunar_api/studio/services/gateway/operations.py) |
| App orchestration | operation 权限、检索/聊天请求、SSE 过程和二阶段字面定位 | [`transport.ts`](../frontend/src/modules/studio/components/Assistant/ai/transport.ts)、[`Assistant.tsx`](../frontend/src/modules/studio/components/Assistant/chat/Assistant.tsx) |
| Chat lifecycle | 历史、轮次、结果持久化与 SSE 取消 | [`chat/service.py`](../services/lunar-api/src/lunar_api/studio/services/chat/service.py)、[`chat/workflow.py`](../services/lunar-api/src/lunar_api/studio/services/chat/workflow.py)、[`streams.py`](../services/lunar-api/src/lunar_api/studio/api/streams.py) |
| Hybrid retrieval | 向量缓存、BM25+、RRF 与版本化发布 | [`retrieval.py`](../services/lunar-api/src/lunar_api/studio/services/retrieval.py)、[`embeddings.py`](../services/lunar-api/src/lunar_api/studio/infrastructure/embeddings.py) |
| Editor compilation | 最终复验、PM/Source transaction、Preview/Accept/Undo | [`proposal-compiler.ts`](../frontend/src/modules/studio/editor/plugins/ai/proposal-compiler.ts)、[`preview.ts`](../frontend/src/modules/studio/editor/plugins/ai/preview.ts) |
| Shared inline formatting | AI 与页面顶部工具栏共用安全标签变换；手动命令解析选区、维护激活态并编译为单一历史事件 | [`inline-formatting.ts`](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/src/formatting/inline-formatting.ts)、[`selection-formatting.ts`](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/src/selection/selection-formatting.ts) |
| Cross-runtime contract | 公共 JSON Schema 唯一维护源、manifest 与前后端共用 request/proposal fixtures | [`contracts/lunar-ai-edit-v1`](../contracts/lunar-ai-edit-v1/README.md) |

## 8. 文档职责

| 文档 | 唯一职责 | 是否代表当前完整能力 |
|---|---|---|
| 本文档 | 当前能力、限制、安全边界、入口和变更清单 | 是 |
| [编辑器 AI 协议 README](../frontend/src/modules/studio/editor/plugins/ai/README.md) | 前端 wire 结构、validator、compiler 与 preview 实现细节 | 否；能力状态链接本文档 |
| [跨运行时契约 README](../contracts/lunar-ai-edit-v1/README.md) | manifest、fixtures 与兼容性维护规则 | 否 |
| [Orchestrator README](../services/lunar-api/src/lunar_api/studio/README.md) | 服务运行、配置、Provider、检索依赖和维护限制 | 否 |
| `docs/LUNAR_AI_*_RFC.md` | 某一能力切片的设计决策和非目标 | 否；属于设计记录 |
| `docs/LUNAR_AI_*_PROGRESS.md` | 某一阶段的任务、历史测试证据和当时风险 | 否；属于进度快照 |

RFC/Progress 中的旧测试数量、阶段百分比或“下一步”不覆盖本文档的当前状态。

## 9. 能力变更检查清单

每次新增或改变 AI 编辑能力，必须在同一变更中完成：

1. 更新本文档中的用户能力、operation、selection 权限和不支持边界。
2. 更新 `contracts/lunar-ai-edit-v1/contract.json`、`schemas/` 与共享 fixtures，并运行 `services/orchestrator/scripts/sync_public_contracts.py` 同步 Python 发布副本；若只新增内部模型语义，也要明确说明为何不新增 wire operation。
3. 同步前端 TypeScript protocol/JSON Schema/validator 与 Orchestrator JSON Schema、Python 关系校验。
4. 同步模型 output schema、prompt、可信 provider resolution 和前端 `allowedOperations`。
5. 补齐 Editor compiler/preview/Undo、Service provider/protocol、App transport 的测试。
6. 运行受影响层 typecheck、tests 和 production build；只把当前可复现结果写入 Progress，不在本文档固定测试数量。
7. 若引入新的安全边界或架构选择，新增/更新对应 RFC；完成后把 RFC 保留为设计记录，不再让它承担总能力清单职责。
