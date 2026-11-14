# lunar-agent

## 仓库应用

| 应用 | 前端 | 后端 | 本地端口 |
| --- | --- | --- | --- |
| Lunar Studio | `frontend/apps/lunar-studio` | Core、Orchestrator | 5000、8000、8001 |
| [DEX Lab](frontend/apps/dex-lab/README.md) | `frontend/apps/dex-lab` | `services/dex-api` | 5173、8002 |

两套应用独立运行，依赖由根目录 `uv run --locked scripts/setup.py` 统一安装。
前端使用 pnpm workspace 管理，后端各自保留独立 uv 环境和锁文件。

lunar-agent 是一个用于审核和修复 PDF 转 HTML 结果的人工工作台。

上游转换或批注服务生成包含 `<add>`、`<del>` 等修订标记的 HTML。审核人员可在
lunar-agent 中对照源 PDF，接受或拒绝每项修改建议，进行有针对性的手工编辑，并保存
或下载审核后的 HTML。

## 当前范围

lunar-agent 当前提供：

- PDF 与 HTML 上传，并按内容去重。
- 审核案例管理，将一个 PDF 与一个 HTML 文件配对。
- PDF/HTML 联动审核工作区，支持页面导航和滚动同步。
- 新增/删除高亮、变更计数、热力条导航及上一处/下一处变更导航。
- 对修订标记执行接受或拒绝操作。
- HTML 富文本和源码编辑，以及跨模式定位与显示。
- 保存、删除、下载 PDF 和下载审核后 HTML 的完整流程。
- AI 聊天、Markdown/公式展示、编辑提案预览及接受/拒绝，并按审核案例保存聊天历史。
- 大文档混合检索、分批索引进度和分块归并摘要。

Core 服务负责 PDF/HTML 审核案例和聊天记录的持久化，Orchestrator 负责模型与检索编排。
后端当前**不会**运行外部转换批注服务。
外部转换批注服务需要由上游独立提供。

## 工作流程

```text
源 PDF + 批注/转换 HTML
                |
                v
          创建审核案例
                |
                v
   对照 PDF 审核富文本/源码 HTML
                |
                v
      接受/拒绝并手工编辑变更
                |
                v
          保存或下载 HTML
```

下载最终 HTML 前，界面要求所有剩余 `<add>` 和 `<del>` 变更均已处理。

## 仓库结构

```text
lunar-agentic/
|-- services/
|   |-- core-service/                FastAPI 审核与文件存储 API
|   |-- orchestrator/                Python / FastAPI 对话、编辑与检索编排
|   `-- dex-api/                     FastAPI DEX 配置与健康检查
`-- frontend/                        pnpm 前端入口与 npm 依赖锁定
    |-- apps/
    |   |-- lunar-studio/            React 审核应用及 lunar-agent 编辑扩展
    |   `-- dex-lab/                 React 钱包工作台
    `-- LUNAR_EDITOR_DATA_FLOW.md     智能编辑器数据流说明
```

## 技术栈

- Core 服务：Python 3.12+、FastAPI、SQLite、文件系统存储、uv。
- Orchestrator：Python 3.12+、FastAPI、Pydantic、JSON Schema、httpx、uv，以及
  兼容 OpenAI 接口的公司 AI Gateway Provider；运行时不依赖 Node。
- 可选的大文档检索：多语言 embedding（当前为 BGE-M3）、Qdrant 稠密检索、
  BM25+ 词法检索和倒数排名融合（RRF）；分批索引上传通过 SSE 报告进度，SQLite
  持久化文本向量缓存及已发布索引记录。
- 前端应用：React、TypeScript、Vite、Redux Toolkit、Ant Design。
- 编辑器：独立 TypeScript 内核 + 原生 React 组件，使用 CodeMirror 6 和 ProseMirror。
- 包管理：pnpm；通用 UI 和 Lunar 编辑器使用已发布的 `@mache-hangar` npm 包。

## 系统架构

```mermaid
flowchart LR
    USER["审核人员"]

    subgraph BROWSER["浏览器 / 前端 :5000"]
        APP["React 审核应用"]
        EDITOR["Lunar 编辑器<br/>SourceDocument 权威"]
        APP --> EDITOR
    end

    subgraph CORE["Core 服务 :8000"]
        CORE_API["FastAPI<br/>文件 + 审核案例"]
        SQLITE[("SQLite 元数据")]
        BLOBS[("PDF / HTML 文件")]
        CORE_API --> SQLITE
        CORE_API --> BLOBS
    end

    subgraph AI["Orchestrator :8001"]
        AI_API["FastAPI<br/>对话 + 检索 API"]
        VALIDATION["JSON Schema + 原生关系校验<br/>可信目标绑定"]
        LEXICAL["BM25+ 词法检索"]
        CACHE[("SQLite 向量缓存<br/>索引发布记录")]
        AI_API --> VALIDATION
        AI_API --> LEXICAL
        AI_API --> CACHE
    end

    GATEWAY["兼容 OpenAI 接口的<br/>公司 AI Gateway"]
    EMBEDDING["多语言 embedding<br/>BGE-M3"]
    QDRANT[("Qdrant 稠密向量")]

    USER --> APP
    APP -->|"文件、案例、已保存 HTML"| CORE_API
    AI_API -->|"聊天记录与状态"| CORE_API
    EDITOR -->|"带版本的有界上下文"| AI_API
    VALIDATION -->|"有界语义请求"| GATEWAY
    GATEWAY -->|"不可信语义结果"| VALIDATION
    VALIDATION -->|"提案或消息"| EDITOR
    AI_API --> EMBEDDING
    AI_API -->|"向量写入 / 查询"| QDRANT
    QDRANT --> AI_API
    LEXICAL --> AI_API
    EDITOR -->|"复验、预览、接受、撤销"| EDITOR
```

权威边界：

- Core 服务是审核案例元数据、PDF/HTML 文件内容及聊天记录的持久化边界。
- `HtmlEditorSession` / Lunar 持有当前 `SourceDocument`。AI 服务不会成为第二个
  文档权威，也不会返回由模型选择的可执行源码坐标。
- 检索仅用于缩小语义候选范围。浏览器依据当前文档版本重建精确候选，随后由
  Lunar 校验并编译提案。
- 模型 Provider、embedding 服务和 Qdrant 是可选的外部运行时依赖；依赖缺失
  或状态过期时，系统会安全拒绝请求。

## 编辑器架构图

基础内核 `lunar-editor-core` 负责 SourceDocument、编译、版本、历史及扩展契约。
ProseMirror 的依赖和版本也由 core 管理，App/共享扩展统一从 `@mache-hangar/lunar-editor-core/pm`
导入 API，无需重复声明 prosemirror-*；MathLive 仅由共享公式扩展管理。
`lunar-editor-react` 提供通用 React 适配器和按需公式/表格扩展。
主应用在 `apps/lunar-studio/src/editor` 装配 lunar-agent 修订、引文、PDF 页码和 AI 协议，
通过产品组件的类型化 ref 与 detail 回调连接页面。
通用包的源码、测试和发布统一在 web-components 仓库维护，本仓库已删除本地组件副本、
Stencil 构建、Turbo、Changesets 和共享包 watch 脚本。App 的业务扩展与集成测试保留。

```mermaid
flowchart TB
    CALLER["业务调用方<br/>保存 / 模式切换 / 接受 / 拒绝"]

    subgraph HOST["App：lunar-agent 编辑器协调层"]
        HTML_EDITOR["HtmlEditorController<br/>React HtmlEditor 挂载"]
        SESSION["HtmlEditorSession<br/>单一 source 权威"]
        AUTH_SOURCE[("完整 HTML SourceDocument<br/>generation + revision")]
        CHECKPOINTS["跨编辑器 Source 检查点<br/>源码模式撤销 / 重做边界"]

        HTML_EDITOR --> SESSION
        SESSION --> AUTH_SOURCE
        SESSION --> CHECKPOINTS
    end

    subgraph RICH["App 组合 + lunar-editor-core Rich 编辑投影"]
        LUNAR["LunarEditorController<br/>接收 content + sourceVersion"]
        PM_STATE["ProseMirror EditorState<br/>可见文档 + Selection"]
        PM_TX["ProseMirror Transaction"]

        subgraph COMPILE["Source Transaction 编译层"]
            ROUTER["compileLunarSourceTransaction"]
            UNIT_COMPILER["SourceUnit Compiler<br/>段落 / 标题 / 容器单元 / Math atom 局部规范化"]
            RANGE_FALLBACK["Source Range Fallback<br/>source-only / review 内纯文本安全回退"]
            REVIEW_COMPILER["Review Compiler<br/>remove / unwrap"]
            STRUCT_COMPILER["Structural Compiler<br/>split / merge / paste / 跨块删除"]
            SCOPED_PROJECTION["局部 Source 子树投影<br/>Stable Parent"]
        end

        SOURCE_STEP["SourceMutationStep<br/>forward / inverse mutation + 正反 SourceMap"]
        REVIEW_STEP["ReviewOperationStep<br/>业务语义和精确 targets"]
        PM_HISTORY["ProseMirror History<br/>Rich Undo / Redo"]

        subgraph RICH_SOURCE["Rich Source 投影状态"]
            SOURCE_PLUGIN["Source Map Plugin"]
            BODY_SOURCE[("Body SourceDocument 投影<br/>继承同一 generation/revision")]
            SOURCE_MAP["LunarSourceMap<br/>element ranges + text spans"]
            STATUS["同步状态<br/>已同步 / 未跟踪 / 冲突"]
        end

        LUNAR --> PM_STATE
        PM_STATE --> PM_TX
        PM_TX --> ROUTER

        ROUTER --> UNIT_COMPILER
        ROUTER -. "unsupported fallback" .-> RANGE_FALLBACK
        ROUTER --> EXTENSION_HOOK["当前 Schema 扩展编译钩子"]
        EXTENSION_HOOK -->|"App review 插件"| REVIEW_COMPILER
        ROUTER --> STRUCT_COMPILER
        REVIEW_STEP --> REVIEW_COMPILER

        UNIT_COMPILER --> SCOPED_PROJECTION
        RANGE_FALLBACK --> SOURCE_STEP
        REVIEW_COMPILER --> SOURCE_STEP
        STRUCT_COMPILER --> SCOPED_PROJECTION
        SCOPED_PROJECTION --> SOURCE_STEP

        SOURCE_STEP --> SOURCE_PLUGIN
        SOURCE_STEP --> PM_HISTORY
        PM_TX --> PM_HISTORY

        SOURCE_PLUGIN --> BODY_SOURCE
        SOURCE_PLUGIN --> SOURCE_MAP
        SOURCE_PLUGIN --> STATUS

        SOURCE_MAP -. "source key / 兼容 text span 定位" .-> ROUTER
        BODY_SOURCE -. "mutation 前置校验" .-> ROUTER

        PM_TX -- "SourceUnit 普通输入<br/>追加惰性 position map" --> SOURCE_MAP
        SCOPED_PROJECTION -- "只追加受影响子树 overlay" --> SOURCE_MAP
    end

    subgraph CODE["lunar-editor-core：Code 投影"]
        CODE_EDITOR["CodeMirror HTML 编辑器"]
        FORMATTER["HTML Formatter<br/>仅格式化显示或显式提交"]
        CODE_HISTORY["CodeMirror 本地历史"]

        CODE_EDITOR --> FORMATTER
        CODE_EDITOR --> CODE_HISTORY
    end

    CALLER --> HTML_EDITOR

    AUTH_SOURCE -- "body projection + sourceVersion" --> LUNAR
    LUNAR -- "getSourceCommit()<br/>html + generation + revision" --> SESSION

    AUTH_SOURCE -- "完整、无损 HTML" --> CODE_EDITOR
    CODE_EDITOR -- "Code commit<br/>重新解析完整文档" --> SESSION

    SESSION -- "采纳 Rich revision<br/>替换完整文档 body" --> AUTH_SOURCE
    SESSION -- "Code/Reset/Checkpoint<br/>开启新 generation" --> AUTH_SOURCE

    STATUS -- "sourceStateChange" --> HTML_EDITOR
    STATUS -- "导出失败" --> HTML_EDITOR
    CHECKPOINTS -- "sourceCheckpointChange" --> HTML_EDITOR

    AUTH_SOURCE -- "最终保存 HTML" --> CALLER
```

架构约束：

- `HtmlEditorSession` 中的完整 `SourceDocument` 是唯一权威源。
- Rich 内部的 `SourceDocument` 是可编辑投影，不是第二个权威源。
- Host 和 Rich 使用同一套 `generation + revision` 协议，旧 generation 的提交会被拒绝。
- 单个段落、标题、直接承载内联内容的列表项/表格单元格或 Math atom 内，普通 transaction 优先按 SourceUnit 编译；整个被编辑单元允许规范化，未编辑单元继续复用原始 HTML。`li` / `td` / `th` 为满足 ProseMirror schema 而生成的 paragraph 只存在于投影层，不会写回 HTML。Review accept/reject 继续由专用编译器负责，page marker 不作为可编辑 SourceUnit。
- 含 HTML comment 等 PM 无法表达的 source-only 内容，或 review wrapper 内无法安全归属 SourceUnit 的纯文本编辑，会进入窄范围 `Source Range Fallback`：只修改一个 exact SourceTextNode，优先保留解析上下文并投影所属 block 子树，要求结果与 transaction 对应节点完全相等；无法局部验证时仍做完整投影校验。不再维护字符级 `projectionChanges` 第二状态。
- `SourceTextNode` 只保留连续 `value`、`originalValue` 和整体 `sourceRange`，不再保存 source/inserted 字符 pieces。未编辑节点与 Undo 恢复后的节点直接复用原始 HTML 切片；被编辑文本节点按确定性 HTML 规则规范化。
- SourceUnit 普通编辑、可局部验证的源码范围回退和结构编辑使用惰性 position maps 和小型 subtree overlay：基础 ranges/text spans 保持结构共享，范围查询通过增量层解析当前坐标；显式全量读取或 overlay 达到阈值时物化压平。
- `SourceDocument.nodes` 使用单层稀疏 persistent overlay：一次普通编辑只记录替换/删除的少量 key，不再 `new Map()` 复制全量节点索引；累计变化达到 1024 项时压平。局部 SourceMap 构建也只遍历临时 root 下可达子树。
- 结构 transaction 优先只投影受影响的 stable-parent 子树中的变化子节点；生成容器段落依赖兄弟上下文或局部校验不足时保留完整 stable parent。边界采样包含的未编辑邻居直接复用原 Source 子树，保留注释与实体。
- Review Accept/Reject 按原始 source key 规划局部 block 范围，合并相邻/重叠目标，保留解析上下文并增量替换 SourceMap；生成段落需要重新组合时扩大到局部父级。局部投影与未修改的 PM 文档共同组成完整校验结果，全部通过后才提交；无法建立稳定局部边界时保留完整校验。
- 父节点查询按不可变 node map 与 `rootKey` 缓存当前可达树的父子索引；首次查询构建一次，后续直接查表。纯文本 mutation 复用索引，SourceUnit 规范化和结构变更按变化的子树更新；大范围脱离或局部投影视图惰性重建，避免逐次扫描兄弟和祖先。`originalParentKey` 继续只表示源码原始归属。
- ProseMirror 文档变化和 `SourceMutationStep` 位于同一个历史事件中。

## Lunar 编辑内核当前问题

目前 source-aware 主链路已经可以工作，并有定向回归覆盖；下表记录仍存在的
问题、风险和已解决事项。“部分解决”表示已有优化，但该项仍有剩余问题；
“设计保留”表示为正确性或增量状态的规模上限保留的机制。“已解决”只针对
对应问题，不表示当前整仓测试全部通过。“待性能验证”表示缺少实际测量，不能直接
视为已复现的性能缺陷。

| 严重程度 | 问题 | 影响 | 解决状态 |
|---|---|---|---|
| 高 | 缺少真实生产文档与浏览器堆内存数据 | 已有固定 1000/300 段合成基准和结构规模断言，但仍缺少真实法律文档在目标浏览器中的解析、IME 输入、粘贴、Accept/Reject、模式切换、导出耗时和 heap snapshot。 | 未解决 |
| 高 | source parent 查询存在重复遍历 | 已按不可变 node map 和 `rootKey` 缓存父索引，纯文本修改复用，结构变更按受影响子树更新；1 万段落预热后查询 50 次的额外兄弟项读取从 50 万次降为 0，首次建索引和大范围变更仍有遍历成本。回归覆盖与边界见[性能说明](docs/LUNAR_SOURCE_PERFORMANCE.md#父节点查询2026-11-03)。 | 已解决（2026-11-03） |
| 中 | 常规结构编辑更新 SourceMap 时急切全量映射 | 结构编辑默认追加增量映射，并优先只投影变化子节点；100/1000/10000 段嵌套文档的合段用例均复用基础数组，新增映射仅包含变化子树。这里不包含达到阈值后的周期压平。详见[局部投影说明](docs/LUNAR_SOURCE_PERFORMANCE.md#局部投影与增量映射2026-11-03)。 | 已解决（2026-11-03） |
| 中 | 可局部验证的源码范围回退仍重投影全文 | 已支持带解析上下文的 block 局部回退；100/1000/10000 段嵌套文档中编辑含注释段落时只投影上下文与该段，并复用基础映射。覆盖 inline review、列表、表格、空文本锚点和 Undo/Redo。无足够局部上下文时仍进入下述完整校验。 | 已解决（2026-11-03） |
| 限制 | 局部校验不足时扩大投影范围，以及增量映射周期压平 | 文本回退或 Review 缺少可验证的 source-backed block 边界时继续完整投影校验；生成容器依赖兄弟上下文时可保留完整局部父级；累计 64 个 SourceMap overlay 后物化压平以限制增量层数量。这些机制仍可能产生较大的单次开销，后续可根据真实浏览器数据继续优化。 | 设计保留 |
| 待评估 | 自定义 Source 撤销数据的真实内存占用尚未验证 | ProseMirror 已负责历史分组与旧事件淘汰，当前使用默认 depth=100。待验证的是 SourceMutationStep 在真实大文档、长会话及大范围粘贴/删除时保留的数据量，需要浏览器堆测量。 | 待性能验证 |
| 高 | 畸形 HTML 的处理边界不明确 | `parse5` 会自动修复部分畸形 HTML，但目前没有明确区分哪些修复可以安全进入 Rich 编辑、哪些情况必须阻止导出、哪些情况只能在 Code 模式修复。 | 未解决 |
| 维护项 | 结构编译职责集中 | `structural-compiler.ts` 已缩减为串联阶段的编排入口；范围规划、节点身份、源码导入、投影校验和选区恢复拆至 `source/structural/`。原调用入口和编译行为保留，拆分前后回归无新增失败。分工见[内核说明](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/README.md#结构编译模块)。 | 已完成职责拆分（2026-11-04） |
| 中 | 常规 Review Accept/Reject 无条件重投影整份文档 | 已改为带解析上下文的局部 block 校验和增量 SourceMap。100/1000/10000 段文档的段内、块级接受/拒绝用例均复用基础映射；覆盖成对/分散目标、70 次连续 Review、跨压平阈值的批次、Undo/Redo 和范围外改动拒绝。缺少稳定局部边界的情况归入上述完整校验机制。详见[Review 优化说明](docs/LUNAR_SOURCE_PERFORMANCE.md#review-局部投影与映射2026-11-03)。 | 已解决（2026-11-03） |
| 中 | 缺少属性测试和 fuzz 测试 | 现有测试主要覆盖已知案例，无法充分覆盖 entity 边界、复杂 mutation 顺序、parser recovery、inverse 组合和随机结构编辑。 | 未解决 |
| 中 | 缺少真实浏览器编辑回归 | 当前 spec 无法完整覆盖中文 IME、原生粘贴/拖放、浏览器 selection、MathLive focus、滚动恢复和跨编辑器历史快捷键等真实交互。 | 未解决 |
| 中 | source 诊断信息不够细 | 目前可以知道 source 进入 `untracked` 或 `conflict`，但缺少编译路径、受影响父节点、投影规模和耗时等信息，生产环境中定位慢操作或偶发冲突比较困难。 | 未解决 |
| 中 | SourceNode 清理策略尚未覆盖结构/review 路径 | SourceUnit、结构编辑和 Review 已统一在事务提交前清理本次变更产生的不可达节点；删除记录纳入正反 mutation，保留移动/unwrap 后仍可达的内容，Undo/Redo 恢复完整节点表。复用已有树校验，不额外遍历整张节点表；历史载荷及实际堆占用仍单独验证。见[清理说明](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/README.md#sourcenode-清理)。 | 已解决（2026-11-04） |
| 低 | 当前说明与历史快照混用 | 已增加统一文档导航，当前数据流、包职责和验证命令与历史 RFC/Progress 分开；旧测试数字和运行器保留阶段语境。后续目录/API 变更需同步引用。 | 已整理（2026-11-03） |
| 低 | 编辑内核测试依赖 Stencil 运行器 | 核心源码与测试已迁入 lunar-editor-core，改用 Jest + ts-jest + jsdom；独立构建和类型检查，旧运行器配置与依赖已移除。 | 已解决（2026-11-03） |
| 限制 | 当前架构不支持多人协同编辑 | `SourceMutationStep` 和 source key 面向单个本地 session，没有远端 operation rebase、共享稳定 identity 和冲突归属协议，不能直接用于多人实时协作。 | 暂不支持 |

## 固定规模性能基准

核心与通用 React 的基础测试随源码在 web-components 仓库维护。修订、AI、业务模式协调和性能合同的集成回归保留于 `frontend/apps/lunar-studio/src/editor/__tests__/`，直接验证 npm 发布产物。

命令（在 `frontend` 中运行）：`pnpm --filter lunar-studio test:editor --runTestsByPath src/editor/__tests__/source/source-performance.spec.ts`。当前完整验证结果与已知基线见[性能说明](docs/LUNAR_SOURCE_PERFORMANCE.md#p2-内核与-react-组件拆分2026-11-03)。

2026-08-14 同一轮本地运行结果：

| 场景 | 固定规模 | 本轮耗时 | 稳定结构断言 |
|---|---:|---:|---|
| 初始化 | 1000 paragraphs | 711.48 ms | 2001 SourceNodes、1000 element ranges、3000 text spans |
| P4 智能全文候选构建 | 1000 paragraphs / 1000 candidates | 292.09 ms | 一次性索引 SourceMap，候选按源码顺序生成，无逐节点全表扫描 |
| 编辑最后一个 SourceUnit | 1000 paragraphs | 22.53 ms | node overlay depth 1、仅 4 个 node changes、1 个 map overlay、基础 ranges/spans 数组同引用 |
| Source Range Fallback | 300 paragraphs | 93.87 ms | 明确重建 300 element ranges / 899 text spans |
| Structural join | 300 paragraphs | 25.25 ms | Source 保持 synchronized、node overlay depth 1 |
| Undo + Redo | 1000 paragraphs | 6.11 ms | 正反 map 复用、最终 node overlay depth 3 |

毫秒值受机器和并发负载影响，测试使用宽松的 30 秒防退化阈值；真正稳定的性能合同是变更条目数量、数组引用复用和 overlay 深度，而不是某个单次毫秒数字。

基准方法、复杂度变化和后续真实浏览器验证项见 [`docs/LUNAR_SOURCE_PERFORMANCE.md`](docs/LUNAR_SOURCE_PERFORMANCE.md)。

2026-11-03 已补齐父节点查询的结构性回归：1 万个同级段落中，同一节点预热后查询
50 次，兄弟数组的额外读取从旧实现的 50 万次降为 0。该计数不包含首次建索引或
mutation 自身的树校验，不代表整次结构编辑为常数耗时。回归同时覆盖 SourceUnit
输入、移动、脱离、重新挂接、局部投影视图、索引压平及 Undo/Redo。

2026-11-03 已补齐局部投影回归：100/1000/10000 段嵌套文档中，修改一个含注释的
段落或合并两个段落时，投影仅包含上下文 section 与变化段落，新增映射仅包含
变化子树。源码范围回退、结构编辑与普通 SourceUnit 的增量层可混用，覆盖列表、
表格、空文本锚点、72 次连续编辑、映射压平和 Undo/Redo。该证据只约束投影规模
与映射共享，不代表整次编辑没有其他线性成本，也不包含真实浏览器耗时结论。

Review 专用编译器也已接入局部投影：同样规模的文档中，常规段内操作仅投影
上下文 section 与所属段落，块级接受仅投影上下文与保留的块，块级拒绝无需重建
其他段落。批次中的位置变化只累计一次，多个局部映射共享基础数组。

## 开发与启动

准备好 Python 3.12+、uv、Node.js 和 pnpm 后，在仓库根目录统一安装：

```bash
uv run --locked scripts/setup.py
```

uv 先安装根目录的锁定开发工具，再由脚本安装三个后端和前端工作区的锁定依赖，
并自动安装 Git pre-commit 钩子及其运行环境。
pre-commit 由根目录 `pyproject.toml` / `uv.lock` 管理，安装在本项目 `.venv`，
无需全局安装或单独执行钩子安装命令。统一入口直接执行钩子安装，
不依赖包管理器是否执行生命周期脚本；`frontend` 下的 `pnpm install` 仅安装前端依赖。

提交时按变更范围检查通用文件问题、两个后端的 Ruff 和格式，以及前端 App 的
ESLint 与 TypeScript。单元测试仍需通过各模块的测试命令执行。
CI、生产依赖安装和不含 Git 信息的源码包跳过本地钩子安装。
需要手动检查整个仓库时，在根目录执行：

```bash
uv run --locked pre-commit run --all-files
```

启动 Core 服务：

```bash
cd services/core-service
uv sync
uv run core
```

API 地址为 `http://127.0.0.1:8000`，Swagger 文档地址为
`http://127.0.0.1:8000/docs`。

在另一个终端启动前端工作区：

```bash
cd frontend
pnpm install
pnpm dev:lunar-studio
```

审核应用地址为 `http://localhost:5000`。

如需使用 `/human-loop/:id` 的 AI 编辑与校验流程，请在第三个终端启动 Orchestrator：

```bash
cd services/orchestrator
uv sync --locked
uv run orchestrator
```

前端从 `frontend/apps/lunar-studio/.env.development` 读取 `VITE_AI_EDITOR_ENDPOINT`，产品代码
没有端点回退。Orchestrator 默认监听 `http://127.0.0.1:8001`，从 Git 忽略的
`services/orchestrator/.env` 加载完整本地运行时
配置，可从 `.env.example` 开始配置。设置 `AI_PROVIDER=gateway`，并提供 Gateway
端点、tenant key、模型、超时及重试参数，即可使用兼容 OpenAI 接口的公司
AI Gateway。AI 服务只负责生成编辑提案；Lunar 始终是 SourceDocument 权威，
并在应用提案前完成校验。

原 Node 服务目录已删除。聊天历史仍存于 Core，无需迁移；新检索默认使用独立的
`lunar_orchestrator_chunks` 集合，首次使用需重建索引。Embedding 与 Qdrant 需独立
提供，本仓库当前没有可用的 Compose 部署文件。完整配置和验证命令见
[Orchestrator README](services/orchestrator/README.md)。

跨运行时 `lunar-ai-edit/v1` 兼容性清单及已接受的 request/proposal fixtures 位于
`contracts/lunar-ai-edit-v1`，作为前后端兼容性基准。前端直接验证共享 fixtures，
Orchestrator 还保留迁移时导出的独立对照样例；协议变化时应同步检查两处数据，
防止协议常量和 wire 数据结构静默漂移。

AI 编辑器当前支持的用户意图、固定 operation、选区权限、安全边界和明确不支持
范围统一维护在
[`docs/LUNAR_AI_EDITOR_CAPABILITIES.md`](docs/LUNAR_AI_EDITOR_CAPABILITIES.md)。
根 README 不再复制各 P 阶段的能力状态；RFC 只保留设计决策，Progress 只保留阶段
证据，协议和 Service README 分别负责实现及运行细节。

在 `frontend` 运行 `pnpm dev` 即可启动应用，通用组件与编辑器无需本地构建或监听：

```bash
pnpm install --frozen-lockfile
pnpm dev
```

## 文档导航

- [项目说明索引、验证入口与维护规则](docs/README.md)
- [系统与服务架构状态](docs/SERVICES_ARCHITECTURE_PROGRESS.md)
- [AI 编辑能力清单（当前能力唯一总入口）](docs/LUNAR_AI_EDITOR_CAPABILITIES.md)
- [编辑器源码与数据流](frontend/LUNAR_EDITOR_DATA_FLOW.md)
- [Source 引擎性能基准](docs/LUNAR_SOURCE_PERFORMANCE.md)
- [服务总览](services/README.md)
- [Core 服务](services/core-service/README.md)
- [Orchestrator 编排服务](services/orchestrator/README.md)
- [前端工作区](frontend/README.md)
- [审核应用](frontend/apps/lunar-studio/README.md)
- [TypeScript 编辑内核](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/README.md)
- [React 编辑器组件](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-react/README.md)
- [lunar-agent App 插件与装配](frontend/apps/lunar-studio/src/editor/README.md)
- [Source 引擎历史设计与迁移](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/docs/source-aware-mutation-progress.md)
