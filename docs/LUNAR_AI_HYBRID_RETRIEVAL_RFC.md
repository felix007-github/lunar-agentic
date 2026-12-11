# Lunar AI 混合检索 RFC（P6）

> 文档角色：P6 设计记录，不是当前完整能力清单。当前支持范围以 [Lunar AI 编辑能力清单](LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。

> **当前实现补充（2026-12-11）。** AI 拆分后，Embedding、Qdrant、BM25／RRF 计算位于 Lunar AI，当前 Embedding 缓存为 AI 进程内可重建缓存；索引发布／CAS 继续由 API 在 PostgreSQL 的 `lunar_retrieval` 中管理，历史 Embedding 缓存表保留。原向量集合与用户 namespace 保留。下文旧 SQLite、缓存持久化描述、目录和阶段验收数字仅为历史证据；当前运行与数据边界以 [架构说明](ARCHITECTURE.md)和 [Lunar AI](../services/lunar-ai/README.md)为准。

状态：已实现 · 设计记录 · 2026-08-20

2026-10-31 实现更新：后端为 Python Orchestrator，词法通道使用 BM25+，
替代原 MiniSearch。文本向量缓存和发布记录持久化到独立 SQLite；新版本先暂存
Qdrant points，完整成功后才切换发布记录。下文的运行时细节已同步这一实现，
原 P6 阶段测试与部署证据仍保留在 Progress 文档中。

实现后的验证状态：自动化编排测试以及真实 BGE-M3 + Qdrant API smoke
已经通过；真实外部检索环境下的浏览器页面验收仍由
[`LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md`](LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md)
中的 `P6-007` 跟踪。当前用户能力以 canonical 能力清单为准。

> 2026-11-03 前端边界：协议、候选、提案和预览在 App 的
> `frontend/src/editor/plugins/ai/`；core 只提供通用 Source/编译/版本/历史，
> 通用 React 包只提供适配器和可选扩展。当前源码链路见[数据流](lunar-studio/EDITOR_DATA_FLOW.md)，
> 验证命令与历史记录口径见[文档索引](README.md)。

## 1. 目标

在不改变 SourceDocument 单一权威和现有 Proposal 安全校验的前提下，
让无选区 AI 编辑能够从完整大文档中定位语义相关内容，而不是只读取按
源码顺序截断的前 5000 个候选。

P6 使用：

- block/section 级检索 chunk；
- 多语言 dense embedding；
- BM25 lexical retrieval；
- Reciprocal Rank Fusion（RRF）；
- 检索命中后再展开成现有 exact SourceText candidate；
- LLM 最终选择 candidateId 并生成 replacementText；
- Lunar 最终校验 sourceKey、version、expectedText 和 SourceMap。

## 2. 非目标

- 向量数据库不保存或序列化完整 SourceDocument。
- 向量命中不直接成为可执行 Source 坐标。
- P6 不允许模型生成 sourceKey、offset、版本或 HTML。
- P6 不把一次 Top-K 检索包装成“全文语义审查”。全文审查需要独立的
  分块任务编排。
- P6 第一版不开放跨表格、跨嵌套列表或任意结构生成。
- P6 不用低质量关键词规则替代 embedding 或 LLM 语义判断。

## 3. 权威边界

```mermaid
flowchart LR
    SD["SourceDocument\n唯一源码权威"]
    CAT["检索目录\n完整 block chunks + candidateIds"]
    IDX["AI 服务索引 API"]
    VDB["Qdrant\n多语言稠密向量"]
    LEX["BM25+\n词法索引"]
    RRF["RRF Top-K"]
    CTX["编辑器\n重新展开精确候选"]
    LLM["LLM\n选择 candidateId + replacementText"]
    PRE["Lunar 预览 / 校验"]
    MUT["SourceMutationStep"]

    SD --> CAT --> IDX
    IDX --> VDB
    IDX --> LEX
    VDB --> RRF
    LEX --> RRF
    RRF --> CTX --> LLM --> PRE --> MUT --> SD
```

向量库只保存检索 chunk、版本元数据和不透明 chunkId。精确 target 仍在
浏览器当前 SourceDocument 中生成；检索返回后，编辑器必须针对同一个
generation/revision 重新展开 candidate，任何版本变化都会使结果失效。

## 4. 检索单元与编辑单元

### 4.1 Retrieval chunk

检索单元按最近可映射 block 聚合，而不是按 SourceTextNode 碎片向量化：

```ts
type AiRetrievalChunk = {
  chunkId: string;
  tagName: string;
  text: string;
  candidateIds: readonly string[];
  headingPath?: readonly string[];
  pageNumber?: number;
};
```

同一个 `p`、`li`、标题或表格单元格中的 inline SourceText candidates 先共享
一个 block draft；相邻短 block 再按源码顺序聚合为目标约 1200 字符、最大
2000 字符的 retrieval window。window 保留全部 candidateIds，因此检索后仍能
在浏览器当前 SourceDocument 中恢复精确候选。超长 block 优先按 candidate
边界切窗；单个超长 candidate 只切分检索文本并复用同一个不透明 candidateId，
不会切分或外传 source target。

### 4.2 Exact edit candidate

编辑单元继续使用已有 `AiDocumentEditCandidate`：

```ts
{
  candidateId,
  text,
  target: { sourceKey, from, to, expectedText }
}
```

检索只负责返回 chunkId。浏览器根据 chunkId 在当前版本重新生成 exact
candidates，再把受字符预算约束的 Top-K candidate 子集发送给 Orchestrator。

## 5. 两阶段协议

### 5.1 建索引

兼容入口：`POST /api/ai-editor/retrieval/index`

请求携带 `conversationId`、`documentId`、`baseVersion` 和完整 retrieval
chunks。服务复用持久化文本向量缓存、只为未缓存文本生成 embedding，再将完整
新版本写入 Qdrant，成功后通过 SQLite 事务发布。BM25+ 在查询时按需构建，
内存 LRU 最多保留 4 份。新版本切换发布记录，旧 points 暂不自动回收。

大文档使用有界分批入口，避免浏览器一次上传数 MB JSON：

```text
POST /api/ai-editor/retrieval/index/start
POST /api/ai-editor/retrieval/index/{uploadId}/batch
POST /api/ai-editor/retrieval/index/{uploadId}/commit
GET  /api/ai-editor/retrieval/index/{uploadId}/events
```

- `start` 固定 conversation/document/version 和总 chunk 数；上传会话 15 分钟
  无活动后过期。
- `batch` 每批最多 256 个 chunk，sequence 必须连续；相同 sequence 和内容可以
  安全重试，重复 chunkId 或不同内容重放会返回冲突。
- `commit` 只有在收到声明的全部 chunk 后才进入 embedding 缓存复用及 Qdrant
  暂存/发布流程；全部写入确认前不会替换已发布索引。相同提交复用同一执行任务。
- `events` 使用 SSE 回传 receiving/indexing/complete/failed。SSE 只承担
  server-to-browser 进度，不承担 chunk 上传；即使 SSE 断开，批次 HTTP 响应仍是
  权威进度回退。
- 上传会话和任务保存在进程内：最多 32 个会话，每个最多 100K chunks / 32M
  UTF-16 字符，请求体最多 64 MiB。服务重启后需重新上传，持久化向量缓存可复用。

### 5.2 检索

`POST /api/ai-editor/retrieval/search`

请求携带同一身份、版本、用户 instruction 和 Top-K。服务执行：

1. 多语言 query embedding；
2. Qdrant dense Top-N；
3. BM25+ Top-N；
4. RRF 融合并返回 Top-K chunkId、rank 和通道分数。

索引不存在、版本不同或 Provider 不可用时返回明确错误，不退化为文档
前缀候选。

### 5.3 编辑请求

前端根据返回 chunkId，从当前 SourceDocument 重新生成 exact candidates，
然后继续调用现有 `/api/ai-editor/chat`。P6 不增加 chat wire operation 或
retrieval 坐标字段；局部候选通过现有 `editCandidatesTruncated=true` 明确标记为
不完整集合。

模型仍只看到 candidateId、editableText、blockText 和结构上下文。

## 6. Embedding 与 Vector Store

- Embedding 使用独立 `EmbeddingClient`，不能复用 chat model 名称做隐式假设。
- `EmbeddingClient` 支持两种显式 wire provider：OpenAI-compatible
  `/embeddings`，以及公司 ACP model-serving
  `/v1/embeddings/{model}`（`texts` → `vectors`）。两者不得在失败时相互隐式退化。
- Embedding 的 endpoint、provider 和 model 独立于聊天模型配置；默认模型名为 `BAAI/bge-m3`，部署时应核对实际模型。
- Qdrant collection 使用 cosine distance 和固定 vector size。
- 服务在 upsert 前拒绝维度不一致、NaN、Infinity 和空向量。
- 每次完整暂存使用独立 `storageId`，point UUID 由它和 chunkId 确定；payload
  包含 storageId、position、chunkId、tagName 和 text。conversation/document/version
  与 storageId 的发布关系保存在 SQLite，payload 不包含源码坐标。
- 批量 embedding 和 Qdrant upsert 必须有有界 batch size。

## 7. 混合排名

P6 使用 RRF，避免直接混合不可比较的 cosine 与 BM25 分数：

```text
rrfScore(d) = sum(1 / (k + rank_channel(d)))
```

默认 `k=60`。dense 和 lexical 各召回 `max(TopK * 4, 50)`（最多 500），融合后去重。
精确短语、法条编号和专有名词由 BM25 通道保留；中英文跨语言语义由
dense 通道召回。

## 8. 版本、隐私与生命周期

- index key 绑定 conversationId + documentId + generation + revision。
- 新 revision 全部写入成功后，通过 SQLite 事务替换同一 conversation/document 的
  发布记录；并发发布使用比较并交换保护，冲突返回 409，失败不破坏旧索引。
- Code commit/new generation 强制重建。
- Rich 编辑导致已有检索结果 stale；前端必须重新检索。
- Qdrant 不保存 sourceKey 或 SourceMap；Orchestrator 不成为文档权威。
- 查询返回前复核发布版本。旧版本、失败暂存 points 和向量缓存尚未自动回收；
  显式清理、TTL 和持久化任务恢复是后续运维工作。

## 9. 退化与失败

- Qdrant/embedding 未配置：返回 `retrieval-unavailable`。
- 索引版本不匹配：返回 `retrieval-index-stale`。
- 没有相关结果：返回空 hits，页面要求用户选择文字或补充条件。
- Top-K exact candidates 超预算：按融合排名保留完整 candidate，不能截断文本。
- 精确全文替换不允许只扫描 retrieved subset；候选不完整时仍拒绝部分替换。

## 10. 验收标准

- 目标位于原第 5000 个候选之后时可以被 dense 或 lexical 通道召回。
- 中文 instruction 能通过多语言 embedding 召回英文 chunk。
- Qdrant payload 不包含 sourceKey、offset 或 SourceMap。
- 检索返回后 document revision 改变，编辑请求被 stale 校验拒绝。
- Top-K 候选仍经过现有 Preview、Accept/Reject、SourceMutation 和 Undo/Redo。
- dense、lexical、RRF、版本隔离、Provider 失败和 HTTP contract 有 focused tests。
- 未配置外部 Qdrant 时测试使用注入式 fake store，不在产品运行时提供 mock。

## 11. 原 P6 阶段验收（历史）

以下保留最初 MiniSearch/Compose 实现的阶段目标；当前 Python 运行时细节见前文，
旧部署资源已删除，不能把这一阶段清单作为当前部署文件清单。

| ID | 切片 | 完成标准 |
|---|---|---|
| P6-001 | RFC 与协议 | 权威、版本、索引和失败契约固定 |
| P6-002 | 编辑器目录 | 可生成完整 block chunks 并映射回精确候选 |
| P6-003 | 检索服务 | Embedding + Qdrant + MiniSearch + RRF 接口通过测试 |
| P6-004 | 前端编排 | index → search → 精确上下文 → chat 闭环 |
| P6-005 | 回归/运维 | 定向测试、配置、README、进度证据完成 |
| P6-006 | 真实环境就绪 | ACP Provider、固定版本 Qdrant Compose 与真实 smoke 验收命令完成 |
| P6-007 | 真实验收 | 真实多语言 embedding + Qdrant + 页面闭环通过；缺少外部环境时必须标记为“阻塞” |
