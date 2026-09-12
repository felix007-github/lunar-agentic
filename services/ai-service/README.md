# AI 服务

这是一个基于 Node.js + TypeScript 的 AI 对话与 Lunar 编辑提案服务。它接收前端
发送的有界 `lunar-ai-edit/v1` 请求，并将语义处理委托给注入的模型 Provider。

该服务不存储 SourceDocument、不编辑 ProseMirror，也不写入最终 HTML。返回的提案
在 Lunar 校验其请求 ID、源码版本、source key、范围和预期文本之前，始终被视为
不可信输入。

产品能力和不支持边界的 canonical 定义位于
[`docs/LUNAR_AI_EDITOR_CAPABILITIES.md`](../../docs/LUNAR_AI_EDITOR_CAPABILITIES.md)。
本文档只负责服务运行时、Provider 和部署细节，不再维护第二套独立能力定义。

## 当前实现

已实现：

- `GET /health`;
- `POST /api/ai-editor/chat`;
- 严格校验请求、Provider 结果和响应；
- 关联请求与基础版本；
- 可注入的 Provider 边界；
- 兼容 OpenAI 接口的公司 AI Gateway Provider；
- 严格校验模型输出，提案坐标由服务端控制；
- 普通问候或说明被兼容 Gateway 直接返回为有界纯文本，或返回缺少 `kind` 的
  message-only JSON 时，安全归一化为协议 `message`；带编辑 `kind` 的 JSON 仍严格
  校验，损坏或越权编辑输出不会通过该降级路径；
- 校验上下文范围、有界对话轮次和源码上下文预算元数据；
- 模型 prompt 将当前编辑器快照视为权威，仅把已接受/拒绝历史作为辅助上下文；
- 支持 canonical 能力清单中列出的全部模型语义动作和 wire operation，并由服务端
  从可信选区、候选、字面匹配和公式锚点解析目标；
- 支持完整 `semantic-blocks/v1` 文档结构上的 `document_summary` 语义输出；摘要请求
  不向模型发送 edit candidate、源码目标或原始 HTML，模型只返回标题、概述和要点，
  服务端绑定为 `upsert_summary`，固定 HTML 模板仍由编辑器确定性生成；
- 支持大文档 `summary-chunk` / `summary-reduce` 两阶段摘要；每次请求仍受 100K
  上下文预算约束，最多归并 64 个按阅读顺序生成的中间摘要；
- 全文摘要固定为英文；模型首次返回中文概述或要点时自动执行一次英文修复，修复后
  仍不符合要求则不生成 proposal；
- 分块模型输出允许缺少展示用 `title`/`summary`、使用 `key_points`、携带无害的
  Provider 元数据、在 JSON 外附带说明，或退化为英文标题与项目符号；仍无法归一化时
  自动修复一次，修复失败则返回具体分块消息而不是通用 502；
- 选区硬锁、原子批次校验和完整字面解析约束，且不向模型暴露源码坐标；
- 使用完整编辑器检索目录、Qdrant 多语言 embedding、MiniSearch 词法排名和 RRF
  进行大文档定位；
- 提供与版本绑定的检索端点并返回不透明 chunk ID；对话前由编辑器重建当前版本的
  精确候选；
- 有界 Gateway 超时/重试和请求取消；
- 已使用 `OpenAI_gpt-5.4-2026-03-05_agenticCP_project` 验证实时 Gateway
  smoke 测试；
- 未配置 Provider 时明确返回 `503 provider-unavailable`；
- 使用注入式伪 Provider 的契约测试和真实 TCP 边界测试。

尚未实现：

- 服务端对话持久化（按设计由前端在每次请求中发送有界历史）；
- 应用认证、限流和部署打包；
- assistant 文本流式输出；
- embedding 增量更新和 Qdrant TTL 自动清理。

## 代码结构与职责边界

服务采用“组合入口 → HTTP 路由 → 业务适配 → 协议/基础设施”的单向依赖结构：

```text
src/
├─ app.ts                         # 仅组装 Fastify、CORS 和各组路由
├─ http/
│  ├─ routes/                    # 按资源拆分的 HTTP 边界
│  │  ├─ health-route.ts
│  │  ├─ ai-editor-route.ts
│  │  ├─ consolidation-routes.ts
│  │  └─ retrieval-routes.ts
│  ├─ request-lifecycle.ts       # 请求取消与连接关闭处理
│  └─ validation.ts              # Zod 错误到 HTTP 错误的映射
├─ providers/
│  ├─ gateway-ai-provider.ts     # Gateway 工作流编排与提案组装
│  └─ gateway/
│     ├─ candidate-operations.ts # 可信候选定位和批量操作解析
│     ├─ formatting-policy.ts    # 行内格式意图归一化
│     ├─ model-output-policy.ts  # no-op、摘要语言和提案策略
│     └─ staged-summary.ts       # summary map/reduce 与单次修复流程
├─ protocol/
│  ├─ lunar-ai-edit-v1.ts        # 稳定的向后兼容导出入口
│  └─ lunar-ai-edit-v1/
│     ├─ constants.ts
│     ├─ primitives.ts           # 锚点、版本和基础 Schema
│     ├─ context.ts              # 文档结构与编辑器上下文
│     ├─ request.ts
│     ├─ proposal.ts
│     └─ response.ts             # Provider/transport 契约和关联校验
├─ llm/                          # Prompt、模型输出解析与模型客户端
└─ retrieval/                    # Embedding、Qdrant、词法检索与索引上传
```

维护时遵循以下边界：

- `app.ts` 不放业务逻辑，只负责依赖注入和路由注册；
- 路由只处理 HTTP 生命周期、输入校验和错误映射，不解析模型语义；
- Provider 负责工作流编排，确定性策略放在 `providers/gateway/`；
- 协议 Schema 不依赖 Provider、HTTP 或检索实现；外部代码继续从
  `protocol/lunar-ai-edit-v1.ts` 导入，内部文件可以继续按领域拆分；
- 模型输出不携带可信源码坐标，所有编辑目标仍由服务端依据已校验上下文解析。

## 环境要求

- Node.js 20 或更高版本；
- pnpm 11.1.3，与前端工作区保持一致。

## 安装与验证

服务固定使用 `pnpm@11.1.3`，与 `frontend/package.json` 中的版本相同。离线开发前
请先安装一次该版本。当缓存的 pnpm 与 `packageManager` 字段一致时，`pnpm dev`
不会尝试下载其他包管理器运行时。

```bash
cd services/ai-service
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

## 运行

当 `services/ai-service/.env` 存在时，`pnpm dev` 和 `pnpm smoke:gateway` 会自动
加载它。真实进程环境变量的优先级更高。`.env` 已被 Git 忽略，严禁提交。

所有运行时配置均通过环境变量提供，服务代码中没有运行时默认值。本地开发时，
将 `.env.example` 复制为 `.env`，然后提供有效的 Gateway tenant key。产品运行时
只支持真实 Gateway Provider 或显式安全拒绝的 `none` 状态。测试提案只在测试内部
注入，不能通过运行时配置选择。

```powershell
Copy-Item .env.example .env
```

```bash
pnpm dev
```

- API: `http://127.0.0.1:8001`
- 健康检查：`http://127.0.0.1:8001/health`
- 对话：`POST http://127.0.0.1:8001/api/ai-editor/chat`
- Consolidation 只读验证：`POST http://127.0.0.1:8001/api/ai-editor/validation`
- 检索索引：`POST http://127.0.0.1:8001/api/ai-editor/retrieval/index`
- 分批检索索引：`POST .../retrieval/index/start` → 重复调用
  `POST .../retrieval/index/{uploadId}/batch` →
  `POST .../retrieval/index/{uploadId}/commit`;
- 检索索引进度：`GET .../retrieval/index/{uploadId}/events`
  (`text/event-stream`);
- 检索搜索：`POST http://127.0.0.1:8001/api/ai-editor/retrieval/search`

前端开发配置：

```env
VITE_AI_EDITOR_ENDPOINT=http://127.0.0.1:8001/api/ai-editor/chat
VITE_AI_RETRIEVAL_ENDPOINT=http://127.0.0.1:8001/api/ai-editor/retrieval
```

### 启用混合检索

为保持向后兼容，`RETRIEVAL_PROVIDER` 默认为 `none`。只有在受支持的多语言
embedding 端点与 Qdrant 均可用后，才应将其设置为 `qdrant`。兼容 OpenAI 接口
的端点配置示例：

```env
RETRIEVAL_PROVIDER=qdrant
AI_EMBEDDING_PROVIDER=openai-compatible
AI_EMBEDDING_ENDPOINT=https://embedding-gateway.example.test/v1
AI_EMBEDDING_API_KEY=replace-at-runtime
AI_EMBEDDING_MODEL=multilingual-e5-large
AI_EMBEDDING_TIMEOUT_MS=60000
AI_EMBEDDING_MAX_RETRIES=2
AI_EMBEDDING_BATCH_SIZE=64
QDRANT_URL=http://127.0.0.1:6333
QDRANT_COLLECTION=lunar_ai_chunks
QDRANT_TIMEOUT_MS=60000
```

同时支持公司 ACP model-serving 契约。该契约向 `/v1/embeddings/{model}` 发送
`{"texts":[...]}`，并读取 `{"vectors":[...]}`。由于内部部署可能在网络边界完成
认证，因此 API key 为可选项：

```env
RETRIEVAL_PROVIDER=qdrant
AI_EMBEDDING_PROVIDER=model-serving
AI_EMBEDDING_ENDPOINT=http://embedding-service.internal
AI_EMBEDDING_MODEL=replace-with-a-multilingual-model
AI_EMBEDDING_TIMEOUT_MS=60000
AI_EMBEDDING_MAX_RETRIES=2
AI_EMBEDDING_BATCH_SIZE=64
QDRANT_URL=http://127.0.0.1:6333
QDRANT_COLLECTION=lunar_ai_chunks
QDRANT_TIMEOUT_MS=60000
```

上述模型名仅为示例，服务不捆绑这些模型。请选择配置端点中可用、且明确针对跨语言
检索训练的模型。当大文档需要 P6 检索时，产品运行时不存在纯词法或文档前缀回退。

本地开发时，先启动固定版本的 Qdrant 容器，再运行真实检索 smoke 测试：

```powershell
docker compose -f docker-compose.retrieval.yml up -d
pnpm smoke:retrieval
```

该 smoke 测试覆盖真实 HTTP 契约、embedding Provider、Qdrant、MiniSearch/RRF
融合、中译英稠密召回、法律引用词法召回和过期版本拒绝。测试不会输出 API key。

### 使用公司 AI Gateway 运行

Gateway 必须提供兼容 OpenAI 接口的 `POST /chat/completions` 端点。
`AI_GATEWAY_ENDPOINT` 是 API 基础 URL，请勿在值中加入 `/chat/completions`。
将公司 Gateway 根 URL 及其他本地开发配置写入 `services/ai-service/.env`：

```env
NODE_ENV=development
AI_PROVIDER=gateway
AI_GATEWAY_ENDPOINT=https://cert-proxy-core.rag-us.use1.dev-searchplatform.nl.lexis.com/
AI_GATEWAY_TENANT_KEY=replace-at-runtime
AI_MODEL=OpenAI_gpt-5.4-2026-03-05_agenticCP_project
AI_TIMEOUT_MS=60000
AI_MAX_RETRIES=2
```

然后运行：

```powershell
pnpm smoke:gateway
pnpm dev
```

`pnpm smoke:gateway` 会通过完整的 AI 服务 request/Provider/response 链路发送一条
将 `Beta` 改为 `Gamma` 的合成编辑请求，且不绑定端口。它不会输出 tenant key。

服务会发送一条 system message 和一份有界的编辑器上下文 JSON payload。该 payload
包含当前指令、选中文本、显式上下文范围、最多 6 轮已完成对话（内容合计不超过
12000 字符），以及上下文预算元数据。服务端无需保存 SourceDocument 副本。

在 `full-document` 模式下，payload 还可以包含最多 5000 个有序可编辑候选。它们的
源码目标只保留在已校验请求内部，并在构造模型 prompt 前移除。

摘要专用请求不携带这些可编辑候选，而是携带最多 5000 个、总内容不超过 100K
字符的 `semantic-blocks/v1`。语义块保持阅读顺序，并提供 request-local
`blockId`/`parentId`/`sectionPath`、标题层级、列表层级与序号、表格行列与表头、
引用以及公式 `display + latex`。这些字段只用于理解文档，不能作为编辑 target。
完整文档超出单次预算时，App 会先按约 60K 正文字符组成有序 Map 组，再按实际序列化的
模型用户 Prompt 执行 90K 预检并自动拆分，最终最多发送 64 个 Map 请求；App 对 Map
请求采用最多 3 个受控并发，AI Service 仍独立校验每个请求的块编号与完整性；
AI Service 分别返回无 proposal 的 `summary-chunk`，最后只根据全部有序
`documentSummaryParts` 处理一次 `summary-reduce` 并创建 `upsert_summary` proposal。

模型只能返回以下语义结构之一：

```json
{"kind":"message","message":"No edit is needed."}
```

```json
{"kind":"replace_selection","replacementText":"Gamma","summary":"Replace the selected term"}
```

```json
{"kind":"replace_candidate","candidateId":"candidate-17","replacementText":"Gamma","summary":"Replace the located term"}
```

```json
{"kind":"replace_all_text","matchText":"prepared by","replacementText":"issued by","summary":"Replace every exact occurrence"}
```

```json
{"kind":"format_all_text","matchText":"Law Commission","targetScope":"matches","addTags":["b"],"removeTags":[],"summary":"Bold every exact occurrence"}
```

```json
{"kind":"edit_batch","edits":[{"kind":"set_math_candidate","candidateId":"math-candidate-1","latex":"x^3"},{"kind":"replace_candidate","candidateId":"candidate-17","replacementText":""}],"summary":"Update the formula and remove its prefix"}
```

```json
{"kind":"format_selection","addTags":["b","i"],"removeTags":[],"summary":"Bold and italicize the selected text"}
```

```json
{"kind":"document_summary","title":"Content Summary","overview":"...","keyPoints":["...","..."],"summary":"Generate the document summary"}
```

模型永远不能提供 source key、offset、request ID 或文档版本。服务在构建
`replace_text`、`format_selection`、`replace_selection`、
`replace_block_range` 或 `set_math_latex` 时，从已校验请求复制这些值。
`document_summary` 同样不能携带 HTML；服务仅把字段绑定到固定模板 ID，编辑器负责
转义、插入/更新、Preview、Accept 和 Undo。单次摘要的 `documentStructure` 缺失、
为空或已裁剪时服务会拒绝；Map-Reduce 请求还会校验分块编号、总数、完整性、顺序和
最终归并预算。旧 v1 客户端仍可使用完整且未裁剪的候选上下文。

`format_selection` 可在一个原子 operation 中添加和/或移除多个安全 inline 标签
（`b`、`i`、`u`、`s`、`mark`、`code`、`sup` 和 `sub`）。每个标签数组中的值
必须唯一，两个数组互斥，至少需要一项变更，并且不能同时添加 `sup` 和 `sub`。
模型不能提供 HTML、任意标签或属性。

为兼容旧客户端，v1 wire 边界仍接受已弃用的 `wrap_selection` 请求和提案，但模型
不会生成这种旧语义结构。当仅支持旧协议的请求最终只添加一个标签且不移除标签时，
服务会将可信 operation 向下转换为 `wrap_selection`；组合添加或任何移除操作都会
返回明确的客户端升级消息，而不是丢失用户意图。新客户端只声明
`format_selection`。

对于 `replace_candidate`，服务先在同一个请求内解析 candidateId。candidate 未知，
或者在已有文本选区时尝试选择 candidate，都会只生成普通消息，不生成提案。

对于 `edit_batch`，每个条目都依据请求内可信文本或公式候选解析。最终的
`replace_text` 和 `set_math_latex` operation 组成一个原子提案；目标缺失、重复、
未发生变化或相互重叠时，整个批次都会被拒绝。

对于 `replace_all_text`，服务要求 `selection:none`、`full-document` 范围和明确完整
的候选集合。它对可信候选文本执行区分大小写的字面扫描，从请求中派生每个目标，
并为每处匹配生成一个现有的 `replace_text` operation。该流程不使用正则表达式或
模糊匹配，不会生成部分批次，并拒绝零匹配、no-op、重叠及超过 100 处匹配。

`format_all_text` 使用相同的完整、区分大小写的字面解析流程。`targetScope: matches`
为每处字面匹配生成一个可信 `format_selection`；`targetScope: containing-blocks`
则为每个包含该字面值的段落式文本块中的全部 exact text run 生成操作。如果初始候选
集合被截断，或目标是完整文本块，服务返回 `literal-format-resolution`；编辑器为该精确
短语重建候选，并绑定字面量、目标范围和标签意图后重新提交。第二次模型响应必须精确
复现该意图，因此服务不会静默地只格式化检索结果的子集。

当编辑器存在非空选区时，App 会先发送 `requestMode: scope-resolution`。这一轮使用
独立提示词，只结合当前指令、选区摘要和受限对话历史判断 `selection` 或 `document`，
不生成 operation，也接触不到源码坐标。只有结果为 `document` 时，App 才用
`selection:none` 重建正式编辑上下文；因此“全文的匹配段落”不再依赖关键词正则，
同时正式编辑请求仍受原有候选绑定、预览和原子接受校验保护。

没有选区时，`replace X with Y` 这样的直接字面指令默认作用于整个文档，即使用户
没有添加 `all` 或 `every` 关键词也是如此。上下文改写和明确指定的单处匹配仍使用
`replace_candidate`。

应用提案前，Lunar 仍会执行最终 SourceDocument/SourceMap 校验。选区范围 operation
必须且只能包含一个 operation。P3 只接受对连续同级 `p`/`h1`–`h6` 单元执行不含
CR/LF 的替换；不同父节点、列表、表格和任意生成结构都会被拒绝。

运行时配置：

| 变量 | 何时必需 | 本地示例 |
| --- | --- | --- |
| `NODE_ENV` | 始终必需 | `development` |
| `HOST` | 始终必需 | `127.0.0.1` |
| `PORT` | 始终必需 | `8001` |
| `CORS_ORIGINS` | 始终必需 | 5000 端口上的 localhost 和 127.0.0.1 |
| `AI_PROVIDER` | 始终必需 | `gateway`（真实模型）或 `none`（明确禁用） |
| `AI_GATEWAY_ENDPOINT` | `AI_PROVIDER=gateway` | 公司 cert proxy 根 URL |
| `AI_GATEWAY_TENANT_KEY` | `AI_PROVIDER=gateway` | 运行时密钥；严禁提交 |
| `AI_MODEL` | `AI_PROVIDER=gateway` | Gateway 模型/部署名称 |
| `AI_TIMEOUT_MS` | `AI_PROVIDER=gateway` | `60000` |
| `AI_MAX_RETRIES` | `AI_PROVIDER=gateway` | `2` |
| `RETRIEVAL_PROVIDER` | 可选；默认为 `none` | `qdrant` |
| `AI_EMBEDDING_PROVIDER` | `RETRIEVAL_PROVIDER=qdrant`；默认保持现有 OpenAI-compatible 行为 | `openai-compatible` 或 `model-serving` |
| `AI_EMBEDDING_ENDPOINT` | `RETRIEVAL_PROVIDER=qdrant` | 兼容 OpenAI 接口的 embeddings API 基础地址 |
| `AI_EMBEDDING_API_KEY` | OpenAI-compatible embedding 必需；model-serving 可选 | 运行时密钥；严禁提交 |
| `AI_EMBEDDING_MODEL` | `RETRIEVAL_PROVIDER=qdrant` | 多语言检索模型 |
| `AI_EMBEDDING_TIMEOUT_MS` | `RETRIEVAL_PROVIDER=qdrant` | `60000` |
| `AI_EMBEDDING_MAX_RETRIES` | `RETRIEVAL_PROVIDER=qdrant` | `2` |
| `AI_EMBEDDING_BATCH_SIZE` | `RETRIEVAL_PROVIDER=qdrant` | `64` |
| `QDRANT_URL` | `RETRIEVAL_PROVIDER=qdrant` | `http://127.0.0.1:6333` |
| `QDRANT_API_KEY` | 启用安全认证的 Qdrant 部署 | 运行时密钥；严禁提交 |
| `QDRANT_COLLECTION` | `RETRIEVAL_PROVIDER=qdrant` | `lunar_ai_chunks` |
| `QDRANT_TIMEOUT_MS` | `RETRIEVAL_PROVIDER=qdrant` | `60000` |

## Provider 契约

Provider 接收已校验请求和 abort signal，并返回普通消息或提案结果。运行时会再次
解析 Provider 输出。request ID 或基础版本不匹配的提案会以 `502` 拒绝，永远不会
到达编辑器。

Gateway 适配器只把官方 OpenAI TypeScript SDK 用作兼容 OpenAI 接口的 HTTP
客户端。实际使用的公司 Gateway 和模型由配置的 `baseURL`、tenant key 和 model
决定；代码中没有硬编码任何 OpenAI 端点或模型。
