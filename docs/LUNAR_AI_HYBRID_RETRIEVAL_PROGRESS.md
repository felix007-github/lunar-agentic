# Lunar AI 混合检索进度（P6）

> 文档角色：P6 阶段进度与历史测试证据，不是当前完整能力清单。当前支持范围以 [Lunar AI 编辑能力清单](LUNAR_AI_EDITOR_CAPABILITIES.md) 为准。
>
> 状态口径：混合检索的产品代码、自动化回归、真实 BGE-M3 与 Qdrant API
> smoke 已完成；`P6-007` 剩余项仅指真实外部检索环境下的浏览器页面验收。
> 因此“功能已实现”与“外部浏览器验收仍在进行”并不矛盾。

> **当前实现补充（2026-12-11）。** AI 拆分后，Embedding、Qdrant、BM25／RRF 计算位于 Lunar AI，当前 Embedding 缓存为 AI 进程内可重建缓存；索引发布／CAS 继续由 API 在 PostgreSQL 的 `lunar_retrieval` 中管理，历史 Embedding 缓存表保留。原向量集合与用户 namespace 保留。下文旧 SQLite、缓存持久化描述、目录和阶段验收数字仅为历史证据；当前运行与数据边界以 [架构说明](ARCHITECTURE.md)和 [Lunar AI](../services/lunar-ai/README.md)为准。

> 2026-10-31 运行时更新：检索已迁至 Python Orchestrator，当前为 Qdrant + BM25+
> + RRF，文本向量缓存和索引发布记录保存在独立 SQLite。旧 Node 目录及部署资源已删除。
> 原阶段百分比、远程环境信息和下方 `pnpm` 测试数字均为历史证据；当前启动与 smoke
> 见 [Orchestrator README](../services/lunar-api/docs/studio.md)。迁移时真实 Gateway 与检索
> API smoke 已通过，完整真实检索到编辑的浏览器验收仍不能由这些 API 结果代替。

2026-11-03：编辑器已分为 lunar-editor-core、lunar-editor-react 与 App 产品装配，
AI 和 Review 属于 App。当前测试入口为 Jest/jsdom，旧 Stencil/Node 测试数字保留
阶段语境；[文档索引](README.md)列出当前命令、已知失败和待迁移的浏览器 harness。

## 目标

用完整文档检索目录、BM25 与多语言 Qdrant 向量检索替代大文档的前缀候选定位，同时保持 Lunar 的 Source 权威和 Proposal 安全边界。

## P6 阶段状态（历史）

| 范围 | 状态 | 进度 |
|---|---|---:|
| RFC 与安全边界 | 已完成 | 100% |
| 编辑器检索目录 | 已完成 | 100% |
| AI 服务混合检索 | 已完成 | 100% |
| 前端编排 | 已完成 | 100% |
| 回归与运维准备 | 已完成 | 100% |
| 真实检索就绪 | 已完成 | 100% |
| 真实外部验收 | 进行中 | 70% |

## P6 总体进度（历史）

`7 个切片中完成 6 个` · `86%` · `[#################---]`

## 恢复工作入口

1. 阅读 `docs/LUNAR_AI_HYBRID_RETRIEVAL_RFC.md`。
2. 原阶段任务板 `docs/archive/lunar-ai-hybrid-retrieval/task-board.xlsx` 仅作历史参考；当前实现与验证入口见[文档索引](README.md)。
3. 运行 `git status --short`，保留用户或其他任务的修改。
4. Editor 入口：`frontend/src/editor/plugins/ai/context-builder.ts`、同目录 `protocol.ts` 和 `frontend/src/editor/runtime/controllers/lunar-editor-controller.ts`。
5. Service 入口位于 Lunar API 的[资源装配](../services/lunar-api/src/lunar_api/runtime/studio/resources.py)和[检索适配](../services/lunar-api/src/lunar_api/integrations/studio/retrieval.py)，以及 Lunar AI 的[检索实现](../services/lunar-ai/src/lunar_ai/services/studio/retrieval.py)。
6. Frontend 入口：`frontend/src/components/assistant/Assistant.tsx` 和 `ai/retrieval.ts`、`ai/transport.ts`。
7. 先运行 focused tests；用户要求不要在每次小改后运行完整 build。
8. 真实联调需独立准备 Embedding 与 Qdrant，在 Orchestrator `.env` 配置端点；使用
   远程 loopback 服务时先建立 SSH 隧道。然后在 `services/orchestrator` 运行
   `uv run scripts/postgres.py test`；跨服务检索用例位于 `services/lunar-api/tests/studio/unit/test_ai_boundary.py`。旧匿名 smoke、Compose 和模型下载脚本已删除。

## 架构切片图

```mermaid
flowchart LR
    E["编辑器完整 chunk 目录"]
    I["索引 API"]
    Q["Qdrant 多语言向量"]
    B["BM25+ 词法检索"]
    R["RRF Top-K"]
    X["编辑器精确候选"]
    C["现有对话/提案编译器"]

    E --> I --> Q --> R
    I --> B --> R
    R --> X --> C
```

## 原 P6 阶段计划（历史）

| ID | 阶段 | 完成标准 | 状态 |
|---|---|---|---|
| P6-001 | RFC 与契约 | 固定 RFC、HTTP schema、Provider 边界和失败代码 | 已完成 |
| P6-002 | 编辑器目录 | 不受 prompt 预算限制的 block chunks 和精确映射 API | 已完成 |
| P6-003 | 检索服务 | Qdrant 稠密检索 + MiniSearch 词法检索 + RRF 的注入式服务 | 已完成 |
| P6-004 | 前端集成 | 无选区时执行 index/search，再构建受预算约束的精确上下文 | 已完成 |
| P6-005 | 验证 | 同步定向/广泛证据、README、配置和风险 | 已完成 |
| P6-006 | 真实环境就绪 | ACP model-serving Provider、Qdrant Compose、真实 smoke 工具 | 已完成 |
| P6-007 | 真实验收 | 真实多语言 embedding、Qdrant 与浏览器页面验收 | 进行中 |

## 当前切片

`P6-007 / 真实外部检索验收 / 进行中`

## 最新发现

| 发现 | 证据 | 决策 |
|---|---|---|
| P4 明确延后超预算二阶段检索 | `LUNAR_AI_SMART_CONTEXT_RFC.md` §9 | P6 作为独立 additive slice，不改 v1 Proposal wire operations |
| SourceTextNode 片段不适合作为 embedding 单元 | inline candidate 可能只有一个词 | block chunk 负责检索，exact candidate 负责执行 |
| cosine 与 BM25 分数不可直接相加 | 分数尺度和分布不同 | 使用 RRF 融合排名 |
| 当前 Core 使用 SQLite | `services/core-service` | 向量库采用 AI Service 独立 Qdrant，不迁移 Core persistence |
| 公司 embedding 不是 OpenAI-compatible wire contract | `agentic-content-platform/.../editorial/embeddings.py` 使用 `/v1/embeddings/{model}` 和 `texts`/`vectors` | 在同一个 `EmbeddingClient` 边界下支持 `openai-compatible` 与 `model-serving`，禁止隐式 fallback |
| 本机没有 Docker，但远程 GPU 服务器可承载检索基础设施 | `10.123.4.202` 的 GPU 0 运行 BGE-M3，Qdrant 与 TEI 仅绑定远程 loopback | 本机通过 SSH tunnel 使用远程服务，不公开 Embedding/Qdrant 端口 |
| TEI 1.9 与服务器 NVIDIA 535 驱动不兼容 | 1.9 要求 CUDA 12.9；`turing-1.6` 使用 CUDA 12.2 | 固定 TEI 1.6 镜像 digest，不升级驱动，避免影响 GPU 1 上已有 VLLM |
| hf-mirror 不满足 TEI 1.6 下载器的 `Content-Range` 要求 | 内置下载器失败；Python Hugging Face client 可完整下载 | 固定模型 snapshot，预下载后让 TEI 从挂载缓存离线启动 |

## P6 阶段测试证据（历史）

下表中的 Node、MiniSearch、Compose、远程服务版本与 `pnpm smoke:retrieval` 属于
原阶段记录，不再作为当前启动指令。当前 Python 可独立执行测试和 smoke。

| 命令 | 状态 | 证据 |
|---|---|---|
| `git status --short` | 通过 | 开始 P6 前工作树干净 |
| `pnpm typecheck`（AI 服务） | 通过 | retrieval/Provider/Qdrant adapter 类型检查通过 |
| `pnpm typecheck`（AI 服务，P6-006） | 通过 | 两种 embedding Provider、配置与 smoke 工具类型检查通过 |
| `pnpm build`（AI 服务，P6-006） | 通过 | 生产 TypeScript 构建通过 |
| `pnpm test`（AI 服务） | 通过 | 60/60；新增 ACP model-serving 分批、可选认证与非法向量拒绝 |
| `pnpm typecheck`（html-editor） | 通过 | 检索目录与精确候选重建通过 |
| `pnpm exec stencil test --spec --runInBand` | 通过 | 177/177；包含完整目录、chunk 过滤、版本过期和 HTML 编辑器委托 |
| `pnpm exec tsc -p tsconfig.app.json --pretty false` | 通过 | 两阶段页面编排与检索 transport 类型检查通过 |
| `pnpm smoke:retrieval` | 通过 | 真实 BGE-M3 + Qdrant：中文查询召回英文条款稠密排名第 1；法条词法排名第 1；过期版本返回 409 |
| 真实 Qdrant + embedding 联调 | 通过 | TEI 1.6.1 / BAAI bge-m3 / FP16 / 8192 tokens；Qdrant v1.19.0；服务仅绑定远程 `127.0.0.1` |
| `pnpm test`（AI 服务，远程联调后） | 通过 | 60/60；首次沙箱并行运行因 Windows `spawn EPERM` 未执行，非沙箱同命令重跑全部通过 |
| `pnpm typecheck`（AI 服务，远程联调后） | 通过 | TypeScript 类型检查通过 |
| 浏览器页面验证 | 未运行 | 按用户要求不代跑网页测试 |
| 分批索引与过程反馈 | 通过 | 相邻小 SourceUnit 聚合为约 1200 字符窗口；每批上传 256 个 chunk；upload session、幂等批次、commit 与 SSE 状态通过服务/前端测试 |

## 未关闭风险

| 风险 | 缓解措施 | 状态 |
|---|---|---|
| SSH tunnel 未运行时 Orchestrator 无法访问远程 loopback 检索服务 | 配置正确的本地转发端口，连接失败时安全拒绝；旧部署文件已删除，基础设施需独立管理 | 需运行环境保障 |
| 真实外部检索环境下的浏览器页面验收尚未完成 | 产品编排和自动化测试已通过，远程服务与 API smoke 已通过；剩余工作是在启用真实 embedding/Qdrant 的 html-detail 页面验证无选区定位与提案闭环 | 进行中；不阻塞“功能已实现”状态 |
| 新 revision 的索引成本 | 当前按文本内容及模型身份持久化复用向量，只计算未缓存文本；Qdrant 仍写入完整新版本，尚未按 source operation 增量更新 | 已缓解，完整大文档耗时待实测 |
| 上传或索引任务因服务重启中断 | 上传会话和任务仍在进程内，重启需重新上传；已缓存向量可复用 | 尚无持久化 Worker 队列 |
| 旧版本和失败暂存向量累积 | 当前通过 SQLite 发布记录隔离版本，未自动回收旧 points 或缓存 | 后续补受控清理 |
| Qdrant 索引成为第二源码权威 | payload 不含 sourceKey；最终 target 在浏览器当前版本重新展开 | 已控制 |
| 大 block 超过 embedding 输入限制 | 只按精确候选边界切窗 | 进行中 |
| 真实大文档产生近 1.5 万个短 block chunk | 相邻短 block 聚合为有界检索窗口，并使用分批 HTTP 上传；SSE 仅回传进度 | 已缓解，待真实页面复验 |
| 检索相关但编辑目标不唯一 | LLM 只能选择已有 candidateId，不确定时返回消息 | 已控制 |

## 更新规则

每次 slice 状态、协议、测试证据、风险或 blocker 改变后同步更新本文档与任务板。未满足 Exit Criteria 的 slice 不得标记 Done。
