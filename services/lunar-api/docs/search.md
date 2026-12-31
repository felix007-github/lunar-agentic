# Assistant

Search 是 [Lunar API](../README.md) 中负责 Assistant 的业务模块。前端入口为 `/assistant`，HTTP 接口保留 `/api/legal` 前缀。Assistant 可以检索 Data Bank、根据原文回答问题并生成可定位的引用，也可以围绕会话中的 HTML 附件连续问答。

## 检索与追问

- Data Bank 支持资料列表查询、指定资料问答、合同核对和通用资料问答。通用问答通过 `library_qa` 读取授权快照，由 Lunar AI 检索证据并生成回答，API 在输出前复验资料版本、原文块和引用。详细规则见 [Data Bank RAG](../../../docs/DATA_BANK_RAG.md)。
- 从 Data Bank 选择「问这份资料」时，Assistant 保存会话的单份资料范围，重新打开会话时恢复选中项。追问可用同一资料的近期对话补全问题。API 每轮重新检查访问范围和资料版本，仅使用所选资料当前正文的证据。缺少可读正文或证据时，会说明依据不足。
- 查询指定公司与我方的合同使用 `DATA_BANK_COMPANY_NAME` 和 `DATA_BANK_COMPANY_ALIASES`。按公开资料 ID 或完整资料名称可以直接定位正文，同名多份需要进一步选择。按公司查询时以签约方原文为依据，回答保留条款和定位信息。字段、别名及合同检索配置见 [Data Bank](../../../docs/DATA_BANK.md)。
- Data Bank 检索结果和会话附件都可接着追问。指向一份资料时读取对应原文，多份资料无法区分时提示选择。全库检索的回答仅引用一份 PDF 时，后续问题可借用同一资料的近期问题和章节名补全指代，回答仍需从当前原文取证。
- 在限定 Data Bank 资料的会话中成功上传 [HTML 附件](citations.md) 后，系统会清除原来的资料范围并打开新附件。上传失败或取消时保留原范围。在预览附件时发送问题会使用该附件，并同步清除会话的旧范围。

旧法律目录、Skill 评估和搜索续跑入口已退役。已有对话、回复及其引用记录仍可读取。Assistant 独立加载会话历史和探测 AI 状态。AI 离线时，历史读取和已完成请求重放仍由 API 提供。状态探测检查 AI 服务身份和模型配置，不调用上游模型。

## 权限、存储与执行

全部 Assistant API 均需登录。对话和请求 ID 只在当前用户工作区查询，管理员同样不能读取他人的私有对话。Data Bank 通过共享资料的权限边界提供可阅读的原文。上传 HTML 并关联会话、从文件建立会话及删除会话由 `ConversationService` 在同一用户的 PostgreSQL 事务中协调 Search 与 Citations。删除会话会解除附件关联，已上传的 HTML 可独立保留。会话和消息使用 `<用户存储前缀>_search`，默认 `lunar_search`。账号隔离见 [Auth](auth.md)。

工作区首次应用 Search 版本 2 迁移时，尚未关联会话的旧公开问答记录会转换成会话。转换保留 `history:<请求 ID>`、消息和引用，旧请求链接仍通过原请求 ID 打开对应会话。迁移与版本记录在同一个 PostgreSQL 事务中提交，之后读取列表和历史链接只查询数据。

每条新请求通过内部 AI 身份握手固定当轮模型配置与实现。重用已完成的 `requestId` 和相同输入可以得到保存的回答。发送、重命名、删除和文件关联按会话互斥，不同会话独立执行。同步存储操作在线程中执行，取消会等待已开始的事务完成。Search 的进程级 `SEARCH_MODEL_CONCURRENCY` 默认 2，范围 1–64。关键执行步骤可按 `requestId` 查询 [结构化日志](../../../docs/development/services.md#执行日志)。

| 入口 | 职责 |
| --- | --- |
| `runtime/search/resources.py` | 资源装配与生命周期 |
| `api/search/routes.py`、`api/search/stream.py` | HTTP 请求与 SSE 生命周期 |
| `services/search/` | 会话问答、资料检索、附件上下文和记忆 |
| `integrations/search/` | 内部 AI 客户端、会话命令及只读文档接口 |
| `repositories/search/` | PostgreSQL 会话、消息和请求记录 |
| [隔离测试应用工厂](../tests/applications/search.py) | 用独立 PostgreSQL 仓储验证模块 |

## 接口

| API | 用途 |
| --- | --- |
| `GET /api/legal/state` | 会话列表、运行状态与本地模型配置信息 |
| `GET /api/legal/ai-status` | 独立探测 AI 服务，返回 `ready`、`unconfigured` 或 `unavailable` |
| `POST /api/legal/conversations` | 创建会话，可传单个 `libraryItemId` 保存初始资料范围 |
| `GET /api/legal/conversations/{id}` | 读取会话 |
| `PATCH /api/legal/conversations/{id}` | 重命名会话，名称 1–100 字符 |
| `PATCH /api/legal/conversations/{id}/library-scope` | 设置会话的单份资料范围。传入 `{"libraryItemId":null}` 清除范围 |
| `DELETE /api/legal/conversations/{id}` | 删除对话、消息及关联请求记录 |
| `POST /api/legal/chat` | 生成回复，支持 SSE。可用单个 `libraryItemId` 指定 Data Bank 资料。指定资料范围与会话附件或澄清选择互斥。保存后 `done` 返回 `conversationId`、`requestId` 和 `cached`，客户端可按请求读取已保存的会话 |
| `GET /api/legal/chat/requests/{id}` | 按请求读取对应会话 |
| `POST /api/legal/chat/metrics` | 当前会话所属用户可为已完成的聊天请求上报 `requestId`、`firstVisibleReplyMs` 和 `totalMs`。耗时为毫秒，成功或重复上报均返回 `204` |

会话快照的 `revision` 随保存递增，旧记录从 `0` 开始。实时回复的 `done` 回执在适用时提供 `assistantMessage`、`previousConversationRevision` 和 `conversationRevision`。发送前的会话版本与回执匹配时，可直接追加本轮消息。版本有差异或回执省略版本时，客户端按请求读取完整会话，保留其他标签页已保存的消息。

同一账号打开相同会话时，标签页之间用会话 ID 通知保存完成。收到通知的标签页使用自己的已登录会话读取最新记录，正在发送的标签页待本轮完成后再同步。

从仓库根目录运行 `uv run lunar-dev` 启动 API、AI 和前端，运行 `uv run scripts/postgres.py test` 执行独立 PostgreSQL 验证。浏览器验证见 [前端开发](../../../docs/development/frontend.md)。
