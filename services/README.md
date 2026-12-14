# 后端项目

后端分为 [Lunar API](lunar-api/README.md) 业务服务与 [Lunar AI](lunar-ai/README.md) AI 服务。前端只访问 API，API 校验用户权限并管理业务数据，通过内部认证协议调用 AI。默认 `uv run lunar-dev` 启动 AI、API 和前端。

| 项目 | 职责 | 运行方式 |
| --- | --- | --- |
| [lunar-api](lunar-api/README.md) | 登录权限、Data Bank、文件与文档版本、会话及业务执行状态 | `uv run --directory services/lunar-api lunar-api`，8000 |
| [lunar-ai](lunar-ai/README.md) | 模型 HTTP/SSE、Prompt、Agent 推理、RAG 计算、编辑提案 | `uv run --directory services/lunar-ai lunar-ai`，8100 |

Assistant 通过 API 提供的授权资料快照回答 Data Bank 和附件问题。旧法律目录、独立 MCP 入口和旧搜索续跑已退役。

## 业务与 AI 边界

API 的 `documents` 管理文件、HTML 资料、保存和版本冲突，`studio` 管理文档轮次、Run、人工处理及索引发布，`search` 管理 Assistant 会话、请求幂等和资料问答，`citations` 管理 HTML 附件及旧标注读取。对应前端前缀为 `/api/files`、`/api/html-documents`、`/api/ai-editor`、`/api/legal` 和 `/api/citations`。

Prompt、模型传输、证据选段、问答和编辑计算集中在 `lunar_ai`。AI 不导入 API，也不连接业务 PostgreSQL；文档写入及版本复验由 API 执行。Studio 的原向量集合与 namespace 保留，索引发布记录继续由 API 在 PostgreSQL 中持久化。历史 Embedding 缓存表保留；当前 Embedding 缓存在 AI 进程内，可在重启后重新计算。模型客户端实现位于 AI 的 `integrations/models/`。

API 的 `create_app` 负责全局认证，`TenantApplications` 按服务端身份选择用户业务应用，初始化后再次复验会话。Data Bank 对登录用户共享，其他私有会话和运行记录按用户隔离。管理员与文档编辑权限、令牌撤销及限制见 [Auth 说明](lunar-api/docs/auth.md)。

每个用户的 `ConversationService` 协调 Search/Citations 事务。`storage/` 提供 PostgreSQL 连接池，`common/` 提供错误、协议、会话锁、并发限制和线程卸载。API 与 AI 使用内部令牌通信。Assistant 的实际模型调用在 AI 中限流。

## 运行与验证

统一安装为 `uv run --locked scripts/setup.py`。API 继续使用原 `DATABASE_URL`、schema 和 `data/` 文件根；本次拆分不迁移或清空业务数据和备份。项目 PostgreSQL 默认 `127.0.0.1:55432`，独立于应用生命周期。已有模型配置仍兼容 API 的私有 `.env`，新配置可集中到 AI 的 `.env`。

API 测试使用独立 PostgreSQL 测试库，AI 测试验证计算、传输和内部协议，跨服务测试验证引用、权限、流式取消、版本冲突和故障边界。启动、配置、完整测试及[执行日志](../docs/development/services.md#执行日志)见[服务开发说明](../docs/development/services.md)，架构见[模块边界](../docs/ARCHITECTURE.md)。DEX 保留在独立实验区，不进入主线默认组合。
