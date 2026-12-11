# Lunar AI Edit v1 跨运行时契约

这里是 Lunar 编辑器前端和 [Lunar API 的 Studio 模块](../../services/lunar-api/docs/studio.md)
之间的兼容性边界。后端统一使用 Python / FastAPI，公开入口保持 `/api/ai-editor/*`。

> 文档职责：这里只维护 wire manifest、fixtures 和兼容性规则。当前用户能力与限制以 [`docs/LUNAR_AI_EDITOR_CAPABILITIES.md`](../../docs/LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

- `contract.json` 记录协议版本、offset 单位、支持的 operation、上下文范围和预算；
- `schemas/` 是公共 AI wire JSON Schema 的唯一维护源，包含 `edit_request`、`edit_response`、`provider_result`、`proposal`、`exchange`、`node_reference` 和 `node_operation`；
- `fixtures/replace-text-*` 覆盖单个 SourceTextNode 替换；
- `fixtures/format-selection-*` 覆盖为可信文字范围添加或移除一组受限安全 inline 标签；运行时允许多个互不重叠的 `format_selection` 组成纯格式原子批次；
- `fixtures/wrap-selection-*` 仅覆盖旧 v1 客户端的 deprecated 单标签添加别名；新客户端不得再广告该 operation；
- `fixtures/replace-selection-*` 覆盖 P2 同一 SourceUnit 内跨 inline 文本替换；
- `fixtures/replace-block-range-*` 覆盖 P3 同父级连续段落/标题替换；
- `fixtures/set-math-latex-*` 覆盖选区内单个公式节点的结构化 LaTeX 修改；
- `fixtures/insert-math-*` 覆盖相对单文本选区前/后插入一个行内公式；
- `fixtures/upsert-summary-*` 覆盖以完整 `semantic-blocks/v1` 阅读结构生成摘要，并用固定模板在文首插入或更新；该请求不携带 edit candidate 或源码 target；
- `fixtures/replace-candidate-request.json` 覆盖 P4 无选区全文候选定位；
- 请求 fixture 必须通过 Studio 模块 的 JSON Schema 和 Python 关系校验；
- proposal fixture 必须同时通过 Studio 模块 和 Lunar 编辑器校验。

这些文件不能代替运行时校验。Studio 模块 仍会校验所有请求，Lunar 仍把返回的 proposal 当成不可信输入。v1 的可选字段和 operation 采用 additive union 演进，旧客户端保持可解析；当前 wire operation 以 `contract.json` 为准，用户能力及选择权限以统一能力清单为准。模型内部语义输出不是 wire operation，必须先由 Studio 模块 绑定请求中的可信 target。

`documentStructure` 是 additive 的只读上下文字段，版本固定为
`semantic-blocks/v1`。它通过 request-local block 关系表达阅读结构，不包含 SourceMap
坐标或 HTML；摘要只有在结构非空且 `truncated=false` 时才允许生成。旧客户端的完整
未裁剪候选摘要路径继续可解析，但新摘要 fixture 以语义结构为基准。

大文档摘要使用 additive 的 `requestMode: summary-chunk | summary-reduce`。Map 请求
携带一个完整、未裁剪的语义分块及其有序编号；Reduce 请求不再携带正文结构，只携带
全部有序 `documentSummaryParts`。每个模型请求仍不超过 100K 内容预算，Map 目标为
约 60K 正文字符，最多 64 块。缺块、重复、乱序、版本变化或预算超限均 fail closed。

`wrap_selection` 是 wire-only 的 deprecated 兼容别名，模型不会输出它。仅当旧请求只允许 `wrap_selection`，且新模型语义恰好是添加一个安全标签、没有任何移除时，Studio 模块 才下转换为旧 proposal；组合添加或移除格式无法无损下转换，会返回升级提示。

`format_selection` 可以在同一 proposal 中出现多次，但这一批必须全部是 `format_selection`，并且所有基准文档范围互不重叠。编辑器按范围倒序构造一个事务，任一目标无效时整批拒绝。

请求可选携带 additive 的 `requestMode: scope-resolution`。该请求复用同一传输端点，
作为普通聊天与文档流程的路由：自包含、无需文档的非编辑问题可直接返回
`kind: message`；需要文档上下文或编辑时返回 `kind: scope-resolution` 与
`scope: selection | document`，不能携带 proposal 或源码坐标。App 在正式文档请求前
执行这一步；判定为全文后可重建 `selection:none` 请求。无选区时的 `selection`
表示无需额外加载全文，不代表实际存在选区。

全文字面格式化不新增 wire operation。Studio 模块 的内部 `format_all_text` 语义会展开成上述纯格式批次；`targetScope: matches` 格式化字面值本身，`targetScope: containing-blocks` 格式化所有包含该字面值的完整文本块。初始候选不完整或目标是完整文本块时，transport 先返回 additive 的 `literal-format-resolution`，编辑器按精确字面值重建完整候选后再次请求。第二次请求绑定原始 `matchText`、`targetScope`、`addTags` 与 `removeTags`，避免模型改变已经定位的意图或只完成部分匹配。

修改 wire protocol 时，必须在同一次变更中更新 manifest、公共 Schema、fixtures、前后端 validator 和契约测试。通用编辑器引擎由 web-components 仓库维护；本目录属于 Lunar App 与 Studio 模块 的业务协议，不随 core/react 编辑器组件迁移。

前端 protocol/validator/compiler 现位于 `frontend/src/editor/plugins/ai/`，
不再由通用 lunar-editor-core 包承载。基础 Source、版本与历史由 core 保证，App 编译器
通过 `@mache-hangar/lunar-editor-core/pm` 使用同一套引擎 API。包边界见[文档导航](../../docs/README.md)。
在仓库根目录可运行 `pnpm test editor --runTestsByPath src/editor/__tests__/ai/protocol.spec.ts src/editor/__tests__/ai/proposal-compiler.spec.ts` 验证相关前端契约。

## 通用节点操作

`schemas/node_operation.json` 定义 `edit_node`：删除、前后插入、替换和前后移动。
`fixtures/edit-node-*` 是前后端共用样例。一个 proposal 中只能包含这一个结构操作，
不能与文字/公式/格式操作混批；所有目标均相对于 baseVersion。

可选的 `context.nodeCandidates` 提供最多 128 个 request-local 节点候选，包含顺序、
父候选、选择参照、类型及有界文字预览。模型只返回 candidateId/destinationId；后端
绑定可信 source 目标，编辑器复验 sourceKey、parentSourceKey、expectedTagName 与版本。
`nodeCandidatesTruncated` 与文字候选、只读 semantic structure 的截断标志相互独立。

插入/替换的 `content` 是受限的 tagName/text/children 数据树，不能包含 HTML 或属性。
父子语法、总节点/文字预算和矩形表格规则由两端原生校验，结构 Schema 及其嵌入副本
须保持一致。模型内部 `edit_node` 使用候选 ID；wire operation 使用绑定后的 source 锚点。

## 同步、测试与发布

公共 Schema 在这里维护，不直接修改 Python 包中的同名副本。从仓库根目录运行：

```powershell
uv run --locked scripts/sync_public_contracts.py
uv run --locked scripts/sync_public_contracts.py --check
uv run --locked --directory services/lunar-api pytest tests/studio/contracts -q
uv build --project services/lunar-ai --offline
```

同步入口位于仓库根目录 `scripts/sync_public_contracts.py`，只依赖 Python 标准库；
`--check` 只检查副本，不写入文件。构建 wheel 和 sdist 时会自动同步七份公共 Schema；
sdist 还携带这整个契约目录及同一份同步脚本，因此脱离仓库也能重新构建。
wheel 不包含维护脚本，Python 运行时只读取包内资源，无需 Node 或仓库根目录。
契约测试检测副本漂移，并用这里的所有 request/proposal 样例验证 Python 结构校验、
关系校验及 transport 响应。前端协议测试也读取这里的全部 proposal 样例。

Python 关系校验实现在 `services/lunar-ai/src/lunar_ai/schemas/studio/contracts.py`，API 的同名模块保留公共契约导出；
模型内部输出、检索、validation 和聊天存储等模块专用 Schema 在
`services/lunar-ai/src/lunar_ai/schemas/studio/contracts/` 中维护。
这些服务专用 Schema 不属于编辑器公共协议。

旧 Node 服务导出工具已移除。Provider 对照样例仍保留在 Studio 模块 测试目录，
作为行为回归基线，不作为公共协议来源；有意改变模型行为时需审查对应期望。
