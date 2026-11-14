# Lunar Source 引擎性能基准

## 目的

这组基准用于防止 Lunar 编辑器 在长文档上重新出现“每输入一个字符就复制或重算整份 Source 状态”的问题。它不是浏览器产品性能结论，而是可重复执行的工程回归基线。

## 执行方式

```powershell
cd frontend
pnpm --filter lunar-studio test:editor
```

2026-11-14 起，lunar-agent 测试直接使用固定版本的 npm 编辑器产物，不再映射本地 core。
core 和通用 React 的包内测试在 web-components 仓库运行；下文的历史包内命令亦指
该源码仓库。App 的业务断言与投影规模监测继续保留。

固定规模用例位于：

```text
frontend/apps/lunar-studio/src/editor/__tests__/source/source-performance.spec.ts
```

测试现运行在独立 Jest/jsdom 环境。下文历史数字保留当时的 Stencil 运行环境，不能直接用于计算迁移后的提速比例。耗时受机器负载影响，因此使用宽松的 30 秒防退化阈值；真正稳定的合同是变更规模、结构共享和同步正确性。

## 2026-08-14 基线

| 场景 | 数据规模 | 本次耗时 | 结构性断言 |
|---|---:|---:|---|
| 初始化 | 1000 paragraphs | 711.48 ms | 2001 SourceNodes、1000 element ranges、3000 text spans |
| 编辑最后一个 SourceUnit | 1000 paragraphs | 22.53 ms | 4 个 node changes、node overlay depth 1、1 个 SourceMap overlay、基础 element/text-span 数组同引用 |
| Source Range Fallback | 300 paragraphs | 93.87 ms | 完整重投影 300 element ranges、899 text spans，结果与 PM Doc 全等 |
| Structural join | 300 paragraphs | 25.25 ms | Source 保持 synchronized、node overlay depth 1 |
| Undo + Redo | 1000 paragraphs | 6.11 ms | 正反 map 复用，最终 node overlay depth 3 |

## 已确认的复杂度变化

### 普通 SourceUnit 输入

旧热点：

```text
new Map(document.nodes)              O(全部 SourceNode)
map 全部 elements/textSpans          O(全部 SourceMap binding)
```

当前路径：

```text
SourceNodeMapOverlay                 O(本次变化 key)
SourceMap subtree overlay            O(受影响 SourceUnit)
惰性 position map                    O(本次 StepMap 数量)
```

1000 段文档编辑最后一段时，基础文档有 2001 个 SourceNode，但 mutation 只记录 4 个变化 key。未受影响的 SourceMap 基础数组不复制。

### 结构编辑

结构编译仍需要找到 stable parent、导入新的局部 Source 子树并验证局部 PM 投影，但临时 projection document 现在只从 `rootKey` 遍历可达节点，不再扫描完整 `document.nodes`。Inserted key 的 reserved set 也只记录本批次新 key。

### 局部投影与增量映射（2026-11-03）

局部投影最初在原 Stencil 宿主中验证，随后已完成 TS 内核与 React 产品层迁移。
当前 `web-components/packages/lunar-editor-core/src/source/scoped-projection.ts` 只依赖 Source 模型，
负责局部不可变投影视图和子树 key 收集，不依赖 Stencil 或 React。

- 源码范围回退通过区间索引选择 exact text span，不再先收集整份文本映射。
- 修改 exact SourceTextNode 后，优先投影所属 source-backed block，保留祖先标签
  作为列表、表格和 review 的解析上下文；局部 PM 节点必须与 transaction 结果全等。
- 没有足够 block 范围时继续完整投影校验；空白规范化若改变替换范围外的内容，
  仍拒绝编译，不放宽源码同步要求。清空文本后的零长度锚点保留，支持继续输入。
- 结构编译优先只投影变化子节点，依赖 generated paragraph 上下文时保留完整
  stable parent；未通过局部验证的尝试不会把协调步骤写入 transaction。
- 边界采样带入的未修改邻居直接复用原 Source 子树，避免 PM 序列化丢失注释、
  实体拼写或属性格式。
- 结构编辑与局部文本回退都追加 subtree replacement 和惰性 position maps，
  未修改的基础 elements/textSpans 数组继续共享。达到 64 个 overlay 后仍物化压平。
- 第一阶段未覆盖 Review Accept/Reject 专用编译器；后续优化与证据见下节。

新增回归入口为 `src/__tests__/source/source-incremental-projection.spec.ts`：

```powershell
pnpm --filter lunar-studio test:editor --runTestsByPath src/editor/__tests__/source/source-incremental-projection.spec.ts
```

| 场景 | 固定规模 | 当前结构断言 |
|---|---|---|
| 编辑含注释的末尾段落 | section 内 100 / 1000 / 10000 段 | 每次投影仅含 section 与编辑段落；新增映射仅含该段，基础数组同引用 |
| 合并相邻段落 | section 内 100 / 1000 / 10000 段 | 每次投影仅含 section 与合并后的段落，基础数组同引用 |
| 解析上下文与历史 | 注释、inline review、直接内容 li/td、NBSP | 与完整投影对照，正文、元素范围、非空文本映射及 Undo/Redo 一致 |
| 连续混合编辑 | 72 次输入、拆段、合段 | 经历 overlay 压平，完整投影对照与区间查询一致，远端段落仍能继续编辑 |
| 粘贴与跨块删除 | 已有文本 overlay 的文档 | 未编辑邻居的注释保留，正反映射与完整投影一致 |

这些计数只约束投影规模与映射共享，不包含首次索引建立、mutation 树校验、
Source 序列化、兄弟数组处理或真实浏览器渲染，不能据此声称整次编辑为常数复杂度。
上方 2026-08-14 表格保留历史全投影基线，不代表当前局部回退的实现。

局部投影阶段验证：11 个定向 suite、166 项测试通过，其中新增局部投影对照回归 16 项；
TypeScript、完整 html-editor 包构建（含现有 React/Vue 输出）及 pre-commit 检查通过。
没有把该结果视为整仓测试或真实浏览器性能通过；已知的整仓基线问题见下方记录。

### Review 局部投影与映射（2026-11-03）

常规 Review Accept/Reject 已从无条件完整投影改为局部投影。Source 层继续使用
精确 `remove` / `unwrap`，不会为了提速重新序列化未编辑的 Source 子树。

- App 的 `frontend/apps/lunar-studio/src/editor/runtime/source/review-projection.ts` 根据旧映射确定 block 范围。段内操作覆盖所属
  source-backed block，块级操作覆盖目标块；重叠范围去重，相邻同父范围合并，
  同时保留中间的注释、空白等 source-only 节点。
- 投影视图保留祖先解析标签，并校验祖先 node type 和属性未变化。删除块后
  generated paragraph 需要合并时，扩大到最近的 source-backed 局部父级重试。
- 从旧 PM 文档与局部投影构造完整预期结果，协调步骤限制在目标范围内；预期
  文档与结果不全等时不能按局部路径提交。范围外额外改动、重复/缺失目标均有
  原子性回归，失败尝试不会追加部分 SourceMutationStep。
- 每批次只追加一次 transaction mapping，其余范围追加无重复位置变化的局部
  replacement；支持同批次两处更新跨越 64 个 overlay 压平阈值。
- 无稳定局部边界时继续完整校验，例如根部 wrapper 解包后变成无 source key
  的普通段落；该边界和周期压平作为设计保留，不代表仍无条件投影全文。

新增回归为 `src/__tests__/review/review-incremental-projection.spec.ts`：

```powershell
pnpm --filter lunar-studio test:editor --runTestsByPath src/editor/__tests__/review/review-incremental-projection.spec.ts
```

| 场景 | 固定规模 | 当前结构断言 |
|---|---|---|
| 段内成对接受/拒绝 | section 内 100 / 1000 / 10000 个无关段落 | 只投影 section 与变化段落，新增映射只含该段，基础数组同引用 |
| 块级接受/拒绝 | section 内 100 / 1000 / 10000 个无关段落 | 接受只投影 section 与保留的块；拒绝仅需 section 上下文；基础数组同引用 |
| 成对/分散批次 | 根部相邻块、两个分散段落 | 保留夹在目标间的注释，多范围映射只累计一次，结果与完整投影一致 |
| 上下文与历史 | 列表、表格、空文档、生成段落合并 | Source、元素范围、文本映射与完整投影对照一致，Undo/Redo 恢复原始 HTML |
| 压平 | 70 次 Review；63 个既有 overlay 后的双范围批次 | 经历压平后仍与完整投影一致，批次不会重复移动后续位置 |

迁移前的新 suite 曾在自身作用域内补齐 Stencil 4.44 MockTokenList 对 `classList.toggle(token,
force)` 的模拟：该版本 mock 只实现单参数，直接测试会把段内 review 误判为 block。
补齐模拟后当时测试与浏览器 force 语义一致，退出 suite 时恢复原实现。当前测试已用
真实 jsdom，不再依赖该 Stencil mock；没有把任一阶段的结果当作浏览器性能数据。

Review 优化轮次验证：新增 27 项 Review 定向回归通过；连同既有 11 个 suite，
共 12 个 suite、193 项测试通过。TypeScript、完整 html-editor 包构建和 pre-commit
检查通过。整仓既有基线问题仍单列记录，未声称全量 spec 或真实浏览器性能通过。

### 父节点查询（2026-11-03）

`findSourceParentKey()` 已改为当前可达树的父子索引，不再逐次校验
`originalParentKey` 祖先链、调用 `childKeys.includes()` 扫描兄弟，或反复从根搜索。
原始父级字段仍服务于源码保真，不作为当前父子关系的权威。

- 缓存以不可变 `document.nodes` 和 `rootKey` 为键，通过 WeakMap 管理生命周期；首次查询从当前根构建一次索引，热查询直接查表。
- 纯文本 mutation 复用已有索引；SourceUnit 新文本 key、移动、插入、删除、unwrap 和 Undo/Redo 根据 node-map delta 更新父子关系，不复制整份父节点 Map。
- 父索引使用单层稀疏 overlay，累计变化达到 1024 项时压平，不保留文档快照引用链。
- 小范围结构修改先移除脱离子树，再从仍可达的父节点挂接新子树，结果与 mutation 顺序无关；原快照和不同根的投影视图相互隔离。
- 若一次变化排除超过 64 个节点，则让新视图在需要时从其当前可达树重建。局部投影不会为被排除的整份文档逐个建立删除项；大范围真实结构编辑仍可能有一次全树建索引成本。
- 可变 `SourceNodeMapOverlayBuilder` 在修改后生成新的稳定视图。发布后的 node map 和节点内容必须保持不可变；构造新快照时使用 overlay 或复制 Map，不能原地修改已发布的 Map。

复杂度回归使用结构计数而非机器耗时：

| 场景 | 旧查询行为 | 当前断言 |
|---|---|---|
| 1000 / 10000 个同级段落，预热后查询同一末尾节点 50 次 | 重复读取 50000 / 500000 次兄弟项 | 两种规模的额外兄弟项读取均为 0 |
| 纯文本 mutation 后查询 | 重新沿祖先链扫描 | 复用原索引，查询不增加兄弟数组读取 |
| 1000 段中的 SourceUnit 规范化输入 | 新文本 key 不能只按 revision 重建整树索引 | 新文本 key 的父节点可直接解析，查询不扫描未修改节点 |
| 从 1000 段限制为一个局部投影视图 | 全文排除项可能反而拖慢局部编译 | 建视图与父查询合计节点读取少于 32 次 |

定向回归入口为 `src/__tests__/source/source-parent-index.spec.ts`：

```powershell
pnpm --filter @mache-hangar/lunar-editor-core test --runTestsByPath src/__tests__/source/source-parent-index.spec.ts
```

当前测试命令已改为独立 Jest，不再经过 Stencil/Jest 包装器。
这些断言不包含 mutation 校验、源码序列化或其他编译路径的成本，不能据此推算
整次输入、结构编辑或大文档页面的提速比例。

父索引修复轮次曾分进程运行 10 个定向 suite、150 项测试通过，覆盖 parent index、source core、
SourceUnit、SourceMap、结构编译、Review、AI proposal compiler、导出、源码范围回退和
固定规模性能合同。TypeScript 检查通过。全量 spec 未判为通过，另有两项已在原始
父查询实现上复现的基线问题：

- `ai/context-builder.spec.ts` 的 `rebuilds one semantic summary chunk from retrieval ids with heading context` 断言失败。
- `source/html-content-model.spec.ts` 的 `preserves mixed inline and block runs inside generic block elements` 在新旧实现上均超过 12 秒的独立验证上限。

这两项没有纳入本次父索引修复，也不能用上述定向通过结果代替整仓通过。

### Undo / Redo

当前引擎在 `web-components/packages/lunar-editor-core/src/lunar-editor.ts` 中调用 `history()`，
沿用 ProseMirror 的默认 `depth=100` 和 `newGroupDelay=500ms`。
历史事件分组、Undo/Redo 栈及旧事件淘汰由 ProseMirror 管理。depth 按事件组计算，
不等于键盘输入次数、Step 数量或固定的内存字节上限。

`SourceMutationStep` 保存 forward、inverse、正向 SourceMap 和反向 SourceMap。它们是不可变引用：基础 SourceNode Map 和 SourceMap binding 数组通过 overlay 共享，而不是为每个 history 事件做深拷贝。

两类 overlay 都有上限：

- SourceDocument node overlay：合并为单层稀疏变化，累计达到 1024 个 key 时压平。
- SourceMap subtree overlay：达到 64 个时物化压平。

这些阈值控制增量数据结构的规模，与历史深度是两个不同的机制。
自定义 Step 随 ProseMirror 历史保留或淘汰；其中的数据在不再被历史、当前状态或
其他对象引用后，由浏览器垃圾回收器回收。

当前待验证的是：真实大文档、长时间编辑和大范围粘贴/删除时，自定义 Source
逆向数据及正反 SourceMap 实际保留多少内存。状态为“待性能验证”，尚无这里已经
发生内存泄漏或内存超标的实测结论。继续使用 ProseMirror 的历史管理，通过堆快照
评估自定义载荷；是否调整历史配置应由测量结果决定。

## P2 内核与 React 组件拆分（2026-11-03）

- `lunar-editor-core` 维护基础 source/schema、PM/CM 引擎、版本、历史及扩展接口，默认不装载业务。
- `lunar-editor-react` 维护通用 React 适配器和独立公式/表格扩展。
- `apps/lunar-studio/src/editor` 维护 lunar-agent 修订、引文、页码、AI 和产品组件装配。
- 主应用及新包已不依赖旧 `html-editor`；随后删除其 Stencil 兼容适配器、demo、专用脚本和检查配置。
- 核心运行、构建和测试均不依赖 Stencil；测试改为 Jest + ts-jest + jsdom。

进一步完成业务分离后：核心 3 个 suite、33 项测试通过；共享 React 3 项通过。
App 编辑器集成测试 26 个 suite、323 项测试中 322 项通过，
`ai/context-builder.spec.ts` 的单 chunk 摘要范围断言仍失败，迁移前已复现。
此前 Stencil mock 环境中的 mixed inline/block HTML 超时用例，在真实 jsdom
运行器中通过。没有跳过或放宽摘要断言。

App 原生 React DOM 回归 6 项通过，覆盖 StrictMode 挂载/清理、稳定 PM view、
最新回调、文档 prop 切换与历史重置、Rich/Raw/Preview 和 Source checkpoint，
以及切换文档时取消旧 Raw 准备任务、拒绝旧 Raw 读取结果写入新文档。
Raw 模式继续使用现有格式化展示；这些结果不代表浏览器产品性能或整仓测试全部通过。

## 统一依赖入口（2026-11-03）

App 和共享 React 包已移除全部 prosemirror-* 直接依赖，统一经
`@mache-hangar/lunar-editor-core/pm` 使用引擎 API。core 管理七个底层包的版本；App ESLint 和
共享包构建阻止恢复直接导入。React 的真实构建产物测试使用该入口创建选区，
验证 view/state/doc 构造器身份、文本修改、Undo 和源码导出。
构建、类型及提交前检查通过；测试结果仍是上节记录的 33、3、62 和 322/323。

## 结构编译职责拆分（2026-11-04）

结构编译的维护性改进已完成：原 1194 行的 `structural-compiler.ts` 拆为
串联阶段的编排入口，范围、身份、导入、投影和选区恢复拆至 `source/structural/`。
分工与依赖边界见[内核 README](https://github.com/felix007-github/web-components/blob/main/packages/lunar-editor-core/README.md#结构编译模块)。

原函数及类型导出保留，SourceUnit、格式化和 App AI 调用路径不变。拆分不改变
编译规则、局部投影范围、mutation/map 提交顺序、Schema 或历史归属；同时删除了
未使用的投影差异描述函数。

本轮在拆分前后分别运行回归：核心均为 33/33，共享 React 拆分后 3/3；
App 编辑集成均为 26 个 suite、323 项中 322 项通过。唯一失败仍是已知的
`ai/context-builder.spec.ts` 单 chunk 摘要范围断言，没有新增失败，也未修改测试断言。
core 构建/类型检查、共享 React 类型与真实产物测试、App 类型检查和生产构建通过。
这些证据验证编辑行为回归，不构成真实浏览器性能或内存改善结论。

## SourceNode 事务清理（2026-11-04）

SourceUnit、普通结构编辑和 Review Accept/Reject 已统一使用核心
`applySourceMutationBatchWithCleanup()`。它在整批操作结束、树校验通过后，
删除本次替换/拆离产生且不再从当前根可达的节点。移动和 unwrap 仍在使用的后代保留。
SourceUnit 原先单独的 canonical subtree 清理已并入此机制。

候选收集只访问被拆离的子树和替换记录；可达性复用已有树校验生成的父子关系。
没有新增整张节点表枚举或第二次未修改子树遍历。清理被追加为显式 forward mutation，
inverse 先恢复被删除节点再恢复父子关系；因此 Step 重放、Undo/Redo 和序列化重放
都包含清理及其逆操作。低层暂存操作保留临时不可达节点的能力，局部投影不做清理。

新增回归先复现了结构拆分以及审阅接受/拒绝后的旧节点残留，再验证清理后的节点表、
连续拆分/合并、移动/unwrap 后代、正反批次序列化和历史恢复。核心 4 个 suite、40 项
通过；App 定向回归 4 个 suite、77 项通过。大文档用例验证清理不增加节点表枚举或
未修改子树的读取次数；这属于算法路径验证，不是浏览器耗时或堆占用测量。
App 完整编辑回归为 26 个 suite、326 项中 325 项通过，唯一失败仍是原有
`ai/context-builder.spec.ts` 的单 chunk 摘要范围断言，没有新增失败。

该机制不全局扫描旧快照中已有的孤立节点，也不删除原始 source backing buffer。
旧 SourceNode 还可能被 history 或尚未压平的 overlay 基础快照持有，按原有生命周期
保留与释放；本项修复当前节点表新增残留，不承诺立即释放全部历史内存。

## 仍需产品环境验证

以下内容不应由 Jest 合成基准替代：

- 真实法律 HTML 的初始化和首次渲染。
- 中文 IME 连续输入、长文本粘贴和跨块删除。
- Review Accept/Reject 与 source-only fallback。
- Code/Rich 模式切换和完整导出。
- Chrome Performance/Memory 中的长任务、堆峰值和 history 保留量。

建议至少选择小、中、大三份真实文档，在现有默认历史配置下分别执行 5 分钟编辑，
并覆盖大范围粘贴/删除，记录 P50/P95、堆峰值和历史数据保留量；再按实测结果决定
是否调整历史配置。
