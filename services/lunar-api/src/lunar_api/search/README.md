# Search

Search 是 [Lunar API](../../../README.md) 同一业务进程内的法律资料搜索模块，与 Documents、Studio、Citations 共用生产入口和端口，不单独部署。公开入口为 `/api/legal`，前端为 `/search`，负责法律会话、流式回复、引用、受控工具调用、SQLite 执行日志和 LangGraph 中断恢复。当前资料为合成演示数据，不连接真实法律数据库。

Assistant 页面支持上传 HTML、[引用标注与文件预览](../citations/README.md)、围绕会话附件连续问答和显式恢复中断的搜索。在仓库根目录运行 `uv run lunar-dev` 可启动包含 Tools 的默认开发组合。前端浏览器验证入口见[前端开发](../../../../../docs/development/frontend.md)。

会话操作使用按会话编号隔离的锁，不同会话可以独立执行；模型调用通过 `SEARCH_MODEL_CONCURRENCY` 限流，允许 1–64、默认并发为 2，并与 Citations 共享容量。SQLite 调用在线程中执行，取消会等待当前事务结束后释放会话锁。

跨库删除、HTML 上传关联及从文件建立会话由应用层 `ConversationService` 统一编排，使用一个事务提交或回滚。公共错误与协议直接使用 `lunar_api.common.errors`、`lunar_api.common.protocol`；项目路径使用根配置 `lunar_api.config`。

该协调器由根应用创建并注入 Search，Search 不依赖其具体实现。附件问答使用注入的 `DocumentReader` 读取不可变文本快照，不直接访问 Citations 仓储或 HTML 解析器；文件归属校验、已有引用的正文提取仍由 Citations 完成，读取实现的指纹参与执行身份。

## 内部结构

| 入口 | 职责 |
| --- | --- |
| `module.py` | 资源装配和生命周期 |
| [`api/search/`](../api/search/) | HTTP 路由、请求契约及 SSE 生命周期 |
| `services/` | 搜索图、会话问答、附件上下文、记忆和恢复 |
| `runtime.py` | 模型身份及实现指纹 |
| `ports.py` | 应用层注入的会话命令、只读文档接口 |
| `storage/`、`infrastructure/`、`ai/` | SQLite/checkpoint、MCP Client、模型传输适配 |
| `app.py` | Search 隔离测试工厂，使用仅操作本模块的会话命令 |

## 依赖与数据所有权

默认存储位于仓库根 `data/search/`：本模块拥有 `search.sqlite3` 中的会话、skill、执行记录，以及 `checkpoints.sqlite3` 中的可恢复进度；同目录的 `citations.sqlite3` 由 Citations 管理。跨模块修改由根应用注入的协调器通过各模块仓储完成，不在 Search 中直接读写引用表。

独立 MCP Tools 提供只读检索能力，Search 通过 MCP Client 调用。`lunar_gateway` 提供进程内模型传输，Search 负责提示词、输出校验和搜索策略。对话与搜索的执行步骤可通过[执行日志](../../../../../docs/development/services.md#执行日志)按 `requestId` 查询。

新一轮聊天生成须配置模型。无附件的新聊天会先取得 Tools manifest，因此即使只是问候，也需要 Tools 在线；已有附件时，文档问答可在 Tools 离线时执行，转为法律资料检索仍需 Tools。已完成请求可按原 requestId 和输入重放缓存，不重新调用模型或 Tools；会话读取、重命名和删除不调用模型。状态查询和含中断任务的历史读取会尝试获取 Tools 身份，离线时仍可读取历史及不可恢复原因，显式续跑将失败。

删除会话会删除本模块业务库内的消息、关联执行和恢复元数据，并解除引用文档关联，正在执行的会话返回 409。该操作不物理清理 `checkpoints.sqlite3` 中的图检查点，也不删除 `citations.sqlite3` 中已上传的 HTML。

## 接口

| API | 用途 |
| --- | --- |
| `GET /api/legal/state` | 模型、工具状态、当前 skill 与会话列表 |
| `POST /api/legal/conversations` | 创建会话 |
| `GET /api/legal/conversations/{id}` | 读取会话，不调用模型 |
| `PATCH /api/legal/conversations/{id}` | 重命名会话，名称 1–100 字符，不调用模型 |
| `DELETE /api/legal/conversations/{id}` | 删除会话、消息与关联执行记录；已上传的 HTML 文件保留 |
| `POST /api/legal/chat` | 回复与搜索，支持 SSE |
| `GET /api/legal/chat/requests/{id}` | 按请求读取会话 |
| `GET /api/legal/chat/requests/{id}/run` | 读取恢复状态 |
| `POST /api/legal/chat/requests/{id}/resume` | 按服务端快照显式继续执行 |
| `POST /api/legal/search` | 执行固定演示任务 |
| `GET /api/legal/searches/{id}` | 读取已保存结果 |

只有已准备持久搜索快照、状态为 interrupted 且仍是会话最后一轮的任务才能显式恢复；理解问题、普通回复和附件问答不提供 checkpoint 续跑。执行绑定模型、读取适配器、工具实现和资料身份；身份变化后拒绝直接续跑旧快照。已有会话、搜索结果和 skill 数据继续读取，历史执行保留原身份，不按当前实现改写。

启动、统一配置与已有数据路径选择见 [Lunar API](../../../README.md#配置与数据)。以下命令从仓库根目录执行：

```powershell
uv run --directory services/lunar-api pytest tests/search -q
```
