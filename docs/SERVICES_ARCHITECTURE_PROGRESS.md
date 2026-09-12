# 服务架构实施进度

> 文档口径：Core/AI 服务拆分的 14 个范围内任务已经完成；后来新增的
> P6 混合检索实现与外部验收单独记录在
> [`LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md`](./LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md)。
> 本文中的文件数量和测试数量是执行当时的证据，不是持续变化的运行时盘点。

## 目标

将 Core 与 AI 作为独立服务运行，再把 HTML 详情工作区连接到带版本的
`lunar-ai-edit/v1` HTTP 边界，同时确保 AI 服务不会成为第二个数据权威。

## 当前状态

| 范围 | 状态 | 进度 |
| --- | --- | ---: |
| Core 服务迁移 | 已完成 | 100% |
| AI 服务运行时 | 已完成 | 100% |
| AI 协议与 Provider 边界 | 已完成 | 100% |
| 契约与回归验证 | 已完成 | 100% |
| HTTP 契约与仅测试使用的 Provider 注入 | 已完成 | 100% |
| 前端到 AI 的 HTTP 集成 | 已完成 | 100% |
| 编辑器闭环验证 | 已完成 | 100% |
| 真实模型 Provider 适配器 | 已完成 | 100% |
| 公司 Gateway 实时验证 | 已完成 | 100% |
| 混合检索运行时 | 已实现 | 见 P6 进度 |
| 真实外部检索浏览器验收 | 进行中 | 见 P6 进度 |
| 部署与生产集成 | 当前范围之外 | 不计入 |

## 总体进度

`14 / 14 个范围内任务已完成` — `100%`

```text
[####################] 100%
```

## 恢复工作入口

1. 阅读本文档及 `outputs/services-architecture/task-board.xlsx`。
2. 在仓库根目录运行 `git status --short`，保留无关的前端修改。
3. `AI-007` 已完成。如需复验，启动已配置的 AI 服务并在
   `/html-detail/:id` 执行真实编辑；Gateway 凭据只允许存在于运行时，严禁将
   key 写入 Git。
4. `E2E-001` 已完成。可在 `frontend/app` 中运行 `pnpm test:e2e:ai` 复验；
   该测试只使用测试进程内的静态响应，不调用真实 LLM。
5. `OPS-001` 仅作为未来待办。部署与生产集成不在当前验收范围内，不应降低
   当前进度。
6. Core 命令在 `services/core-service` 中验证，AI 命令在
   `services/ai-service` 中验证，前端命令在 `frontend/app` 中验证。
7. AI 服务相对于 SourceDocument 必须保持无状态。它可以接收对话历史，但每个
   编辑提案都必须由 Lunar 校验。

## 架构分层图

```mermaid
flowchart LR
    UI["前端 / Lunar 编辑器"]
    CORE["Core 服务\nFastAPI :8000"]
    AI["AI 服务\nNode.js / Fastify :8001"]
    PROVIDER["公司 AI Gateway"]
    EMBEDDING["多语言 Embedding"]
    QDRANT["Qdrant 稠密向量"]
    BM25["MiniSearch BM25"]

    UI -->|"文件、审核案例、最终 HTML"| CORE
    UI -->|"带版本的 AiEditRequest"| AI
    AI -->|"有界 prompt + schema"| PROVIDER
    PROVIDER -->|"不可信提案或消息"| AI
    AI -->|"检索 chunks / 查询"| EMBEDDING
    EMBEDDING --> QDRANT
    BM25 --> AI
    QDRANT --> AI
    AI -->|"与请求关联的响应"| UI
    UI -->|"依据 SourceDocument + SourceMap 校验"| UI
```

## 阶段计划

| 阶段 | 范围 | 完成标准 | 状态 |
| --- | --- | --- | --- |
| 1. 服务布局 | 将 FastAPI 和持久化数据迁入 `services/core-service` 并更新路径 | 根目录不再有 `backend/`；Core 测试和检查可从新路径运行 | 已完成 |
| 2. AI 运行时 | Node.js TypeScript 服务、健康检查、配置和生命周期 | typecheck/build/smoke import 通过 | 已完成 |
| 3. AI 契约 | 严格的 v1 请求/响应校验与可注入 Provider | 成功与失败契约测试通过 | 已完成 |
| 4. HTTP 验证闭环 | 生产 HTTP transport，以及仅测试使用的注入/静态 Provider 行为 | 有效提案穿过真实 TCP/fetch 或浏览器 HTTP 边界，运行时不存在伪 Provider | 已完成 |
| 5. 前端集成 | 开发环境 Vite 配置通过纯 HTTP 产品 transport 调用 AI 服务 | HTML 详情页向 8001 端口发送带版本请求，并展示可处理的失败信息 | 已完成 |
| 6. 编辑器闭环 | HTTP 边界上的选区、提案预览、接受/拒绝和过期保护 | 浏览器证据证明由 SourceDocument 控制应用，包括同级列表块替换 | 已完成 |
| 7. 真实 Provider | 连接公司 AI Gateway 和受约束的模型输出适配器 | 适配器测试通过；公司 Gateway 实时请求返回有效提案 | 已完成 |
| 8. 部署 | Gateway、容器、可观测性和对话持久化 | 仅在明确决定生产发布后重新进入 | 当前范围之外 |

## 当前工作切片

`没有正在实施的切片——当前范围内验收已经完成。`

2026-08-25 在既有架构上完成了全文摘要 MVP：App 的专用按钮只读构建完整
`selection:none` 上下文；AI Service 只接受结构化 `document_summary` 字段并绑定为
`upsert_summary`；Lunar 使用 `document-summary-v1` 固定模板在文首插入或更新唯一
摘要块。该能力复用现有 Preview/Accept/Reject/stale/Undo 链路，不让模型生成 HTML
或源码坐标。摘要专用请求现已升级为 `semantic-blocks/v1`：不再发送用于修改定位的
`editCandidates`，而是按阅读顺序提供标题路径、段落、嵌套列表、表格、引用和公式
语义。小文档在 100K 字符、5000 个语义块预算内单次处理；更大的文档现已按阅读顺序
执行 Map-Reduce：先以约 60K 正文字符组成语义分块，再测量每个模型用户 Prompt 的实际
序列化长度；超过 90K 时按阅读顺序自动二次拆分，最多 64 组。逐块完成后再用全部有序
中间摘要归并，任一分块缺失、裁剪或版本变化均不生成部分摘要。

同日根据页面验收反馈，摘要 Preview 改为直接复用最终 `document-summary-v1` DOM
结构和 CSS；摘要标题固定为 `Content Summary`，概述和要点要求英文。模型首次返回
中文时 AI Service 会自动执行一次英文修复，仍非英文则拒绝生成提案。

2026-08-26 根据 205 页测试文档的页面反馈补齐了分块运行时容错和可视进度：界面显示
已完成块数与进度条，并在错误中指出具体块；Gateway 分块结果缺少展示字段或多出无害
元数据时可归一化，JSON 外包裹文本、`key_points` 或英文标题/项目符号结果也会被
安全归一化；字段无效时自动修复一次，连续失败则返回业务消息而不是 502。随后依据
失败请求复核发现：第 3 块虽只声明使用 59,067 个正文字符，但完整 HTTP JSON 已达到
135,728 字符，其中包含 508 个结构块。App 现改为在调用模型前预构建全部分块并以真实
模型用户 Prompt 长度做 90K 预检，避免只按正文长度估算而再次发送过大的分块。

同日继续针对 205 页文档的等待时间进行优化：App 将相互独立的 Map 请求改为最多 3 个
受控并发，仍按 `chunkIndex` 保存结果并在全部成功后才进入 Reduce；任一分块失败会取消
同批未完成请求。进度区从首个模型请求发出时开始显示每秒更新的 `mm:ss` 墙钟耗时，
计时包含 Gateway 排队、网络和模型响应等待，完成或失败消息也会保留最终耗时。

普通聊天输出也完成了兼容性收口：Gateway 对“你好”等非编辑请求直接返回自然语言，或
返回缺少 `kind` 的 message-only JSON 时，AI Service 会把有界文本安全归一化为协议
`message`，不再上抛通用 502。带编辑 `kind` 的 JSON、损坏的 JSON 编辑片段和越权字段
仍按严格 Schema 失败关闭，纯文本降级路径永远不会创建 proposal。

`AI-006` 已完成：服务可以选择兼容 OpenAI 接口的 Gateway Provider，使用 tenant
key 认证，传播取消信号，应用有界超时/重试配置，校验模型语义 JSON，并从可信
请求坐标构建最终提案。`AI-007` 也已完成：已配置 Gateway 的实时请求返回了与
请求关联的有效提案，真实页面
`html-detail/008ea96ea08a4711b087b0d0cf46aa41` 完成了选区、预览、接受、
SourceDocument/HTML 更新和 Undo 恢复。

`E2E-001` 已完成：可重复的 Chromium 场景覆盖有界上下文与历史、预览、
接受/拒绝、SourceDocument 导出、Undo/Redo、过期保护和同级 `li` 块替换。
静态响应只在测试进程内部注入。

`OPS-001` 仍作为未来待办保留，但用户已于 2026-08-18 明确将部署和生产集成
排除在当前验收范围外。它不属于 14 个范围内任务的分母。因此服务拆分范围保持
`14 / 14`；P6 外部检索验收使用自己的分母，不改变此结果。

## 最新发现

| 发现 | 证据 | 决策 |
| --- | --- | --- |
| Python 不接受 npm 风格的 scoped 包名 | 初次 `uv sync` 构建失败 | 发行包使用 `wukong-redline-core-service`，导入包使用 `core_service`，CLI 使用 `core` |
| Core 数据完整迁移 | 迁移时前后盘点 | 迁移时有 35 个文件、18,146,105 字节保存在 `services/core-service/data`；这是历史证据，不是当前可变数据盘点 |
| 前端已支持可配置的 AI HTTP 端点 | `VITE_AI_EDITOR_ENDPOINT` transport | 在 AI 服务中实现 `/api/ai-editor/chat` |
| 公司 Gateway 提供兼容 OpenAI 接口的模型边界 | 转换项目的 LiteLLM/AI Gateway 模式 | 使用官方 Node SDK 作为兼容 HTTP 客户端，同时保持 `AiProvider` 与供应商无关 |
| 模型输出不能拥有源码身份 | Gateway Provider schema 与提案组装器 | 模型只返回消息或替换文本；服务复制请求中的可信版本和范围，Lunar 再校验提案 |
| 确定性/正则 Provider 可能被误认为产品 AI | Provider 盘点与 HTTP 测试 | 运行时模式只有 `none`/`gateway`；静态行为仅存在于测试中 |
| HTTP 错误曾丢弃结构化服务错误消息 | `createHttpAiEditTransport()` | transport 现在解析有界服务错误 envelope，并保留安全回退消息 |
| 请求取消曾监听原始请求的 `close` 事件 | `services/ai-service/src/app.ts` | 现在只在客户端主动中止或响应未完成即关闭时执行取消 |
| Vite HMR 使 `networkidle0` 无法作为可靠就绪信号 | 首次 `pnpm test:e2e:ai` 在导航时超时 | 先等待 DOM 内容，再以投影后的 ProseMirror 内容作为业务就绪条件 |
| 真实浏览器选区必须覆盖法律文档的列表结构 | 页面 `008ea96ea08a4711b087b0d0cf46aa41` 与同级 `li` 回归 | 使用语义文本范围和稳定测试 ID，同时覆盖单段文本及同级列表块替换 |
| 已配置的公司 Gateway 可穿过生产编辑器边界 | 实时页面选中 `advertisement`；模型返回 `replace_text` 值 `advertising notice`；接受后 SourceDocument HTML 改变，Undo 恢复原文 | 将 `AI-007` 标记为已完成，但不记录端点或凭据值 |

## 最新测试证据

| 命令 | 状态 | 证据 |
| --- | --- | --- |
| `uv sync` | 通过 | 从迁移后的源码构建并安装 `wukong-redline-core-service` |
| Core 入口点元数据检查 | 通过 | `core -> core_service.__main__:main` |
| `uv run pytest` | 通过 | 26 个测试通过；出现一条上游 Starlette/httpx 弃用警告 |
| `uv run ruff check .` | 通过 | 所有检查通过 |
| `uv run ruff format --check .` | 通过 | 16 个文件已正确格式化 |
| AI 服务 `pnpm typecheck` | 通过 | TypeScript 项目检查无错误 |
| AI 服务 `pnpm build` | 通过 | 生产 TypeScript 构建无错误 |
| AI 服务 `pnpm test` | 通过 | 服务拆分验收时有 6 个 suite、36 个测试通过；更新的检索证据维护在 P6 进度文档中 |
| 工具前端 `pnpm exec tsc -b --pretty false` | 通过 | 应用项目引用检查无错误 |
| 工具前端定向 ESLint | 通过 | 修改过的 AI transport/配置文件通过 lint |
| 工具前端 `pnpm build` | 通过 | 构建 3,712 个模块；仅保留已有的 chunk 大小警告 |
| Lunar 定向回归 | 通过 | 16 个 suite、163 个测试通过，包括同级列表提案编译、预览、SourceDocument 同步和 Undo/Redo |
| 全文摘要语义结构回归（2026-08-25） | 通过 | AI Service 8 个 suite、100 项测试；Lunar 17 个 suite、232 项测试；App AI transport 24 项测试；AI Service/Editor/App 类型检查与生产构建通过 |
| 大文档摘要与普通聊天容错回归（2026-08-26） | 通过 | AI Service 8 个 suite、109 项测试（新增纯文本聊天与 message-only JSON 安全降级）；App AI transport 29 项测试（覆盖并发上限与结果顺序）；AI Service/App 类型检查、定向 ESLint 与生产构建通过；全量 App ESLint 仍有 6 个无关历史错误 |
| 前端 HTTP 消息闭环 | 通过 | `/html-detail/:id` 显示 `AI Service (HTTP)`，并通过 8001 端口收到服务的无选区响应 |
| `pnpm test:e2e:ai` | 通过 | 真实 Chromium 完成选区 → HTTP transport → 预览 → 接受/拒绝 → 源码导出 → Undo/Redo、过期保护和同级 `li` 替换 |
| 实时 `POST /api/ai-editor/chat` | 通过 | 已配置的公司 Gateway 返回与请求关联的 `replace_block_range` 提案，保留源码目标及 `Beta Gamma` 替换值 |
| 实时页面 Gateway 闭环 | 通过 | 在 `html-detail/008ea96ea08a4711b087b0d0cf46aa41` 中，真实模型预览 `advertising notice`；接受后 SourceDocument HTML 改变，Ctrl+Z 恢复原文 |

## 未关闭风险

| 风险 | 缓解措施 | 状态 |
| --- | --- | --- |
| 移动 `.venv` 会破坏绝对解释器路径 | 在新位置使用 `uv sync` 重建 | 已解决 |
| 已存储的审核数据丢失 | 完整迁移 `backend/data` 并核对文件数和字节数 | 已解决 |
| AI Provider 输出违反编辑器协议 | 返回前校验 envelope、源码版本和请求关联 | 已控制 |
| AI 服务成为另一个文档权威 | 每次请求只发送带版本的有界上下文；永不持久化 SourceDocument | 已控制 |
| 公司 Gateway 实时行为未验证 | 真实页面和直接块范围 HTTP 请求均返回与请求关联的有效提案 | 已解决 |
| 部署、认证和对话方案仍未确定 | 仅在明确决定生产发布后重新进入范围 | 当前范围之外 |
| 仅测试使用的静态 Provider 被误认为产品 AI | 运行时 Provider 模式只有 `none`/`gateway`；静态 Provider 保留在测试内部 | 已控制 |
| 前端静默回退到伪行为 | 产品代码没有 Mock transport；生产环境必须配置显式端点 | 已解决 |
| 缺少浏览器级“选区到接受”完整回归 | `pnpm test:e2e:ai` 控制语义 ProseMirror 范围和稳定测试 ID | 已解决 |

## 更新规则

任务状态、当前切片、测试结果、风险、范围决策或总体百分比变化时，必须同步更新
本文档和任务板。只有真实执行完成标准后，才能将真实模型工作标记为“已完成”。
在用户明确将部署重新纳入范围前，部署仍保持排除状态。
