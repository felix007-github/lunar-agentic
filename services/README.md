# 后端项目

后端保持**两个服务和一个进程内共享库**。业务代码统一在 [Lunar API](lunar-api/README.md)：一个模块化 FastAPI 应用、一个端口、一份依赖清单和 uv 环境；[Tools](tools/README.md) 独立提供 MCP 能力；[Lunar Gateway](lunar-gateway/README.md) 作为 Python 库由 API 导入。

| 项目 | 类型与职责 | 运行方式 |
| --- | --- | --- |
| [lunar-api](lunar-api/README.md) | 业务服务：文件、AI 编辑、法律搜索、引用标注和流程查询 | `uv run --directory services/lunar-api lunar-api`，端口 8000 |
| [tools](tools/README.md) | 能力服务：MCP 接口与只读合成法律资料检索 | `uv run --directory services/tools tools`，HTTP 4322；可选 stdio |
| [lunar-gateway](lunar-gateway/README.md) | 共享库：模型 HTTP/SSE、显式配置辅助和实现指纹 | 发行名 `lunar-gateway`，导入 `lunar_gateway`，无独立进程或端口 |

Lunar API 的业务模块位于同一个 `src/lunar_api` 命名空间：

| 模块 | 职责 | API 前缀 |
| --- | --- | --- |
| [documents](lunar-api/src/lunar_api/documents/README.md) | 文件、审阅案例、HTML 与聊天存储 | `/api/files`、`/api/review-cases` |
| [studio](lunar-api/src/lunar_api/studio/README.md) | 文档 Agent、摘要、修改提案、人工处理、检索和 Run | `/api/ai-editor` |
| [search](lunar-api/src/lunar_api/search/README.md) | 搜索会话、skill、LangGraph 与 checkpoint | `/api/legal` |
| [citations](lunar-api/src/lunar_api/citations/README.md) | HTML 引用识别、自动标注与导出，复用 Search 配置和数据根 | `/api/citations` |
| `flows` 查询层 | 读取 Studio 与 Search 已保存的运行记录 | `/api/flows` |

只读 `/api/flows` 查询层保留对话流程及跨应用运行查看，通过模块方法读取已保存的记录，不拥有独立存储。Studio 直接调用异步文档聊天适配器。Studio 与 Search 保存各自的执行日志，不再向 RSI 投递快照或事件；模块不互相打开对方数据库。

`application/` 负责跨模块会话与引用关联的事务编排；`common/` 提供公共错误、HTTP 协议、请求限制、会话锁、模型并发限制及线程卸载。Search 与 Citations 的跨库修改统一提交或回滚，会话级互斥与模型调用总并发分别控制。Search/Citations 的同步存储操作和 Studio 文档聊天适配器使用公共线程封装，同步路由由 FastAPI 线程池处理。

跨模块协调器由根应用创建并注入，业务模块不负责装配应用层。Documents、Studio 和 Search 使用各自的 `module.py` 作为装配入口；Search 将 HTTP 路由放在 `api/`，业务逻辑放在 `services/`。附件问答通过只读 `DocumentReader` 接口取得文本快照，HTML 解析和文件归属校验留在 Citations 内部。

Search 通过 MCP Client 使用 Tools，不导入 Tools 能力源码。Tools 当前提供十条固定合成资料，独立边界用于验证 MCP、独立发行及其他客户端复用。模型 Gateway 库只提供传输和响应策略，提示词、业务流程及持久化留在 Lunar API；外部模型 Gateway 是它访问的远端服务。

Documents、Studio、Search、Citations 的数据与会话协作保留在同一业务进程。当前按单实例运行；后续出现明确的独立资源、权限隔离或发布需求时，再评估新的服务边界。完整依据见[架构说明](../docs/ARCHITECTURE.md)。

统一开发入口为根目录 `pnpm dev:platform`，默认启动前端 5100、API 8000、Tools 4322。业务数据默认位于仓库根 Git 忽略的 `data/{documents,studio,search}`，显式数据根可强隔离。本机数据已集中，旧业务服务目录已清理，原始数据与配置另存已验证压缩备份于 `data/backups/`；清理独立于保留源文件的迁移器。配置、数据迁移、测试和独立启动见[服务开发说明](../docs/development/services.md)。DEX API 位于[实验区](../experiments/dex/api/README.md)，不进入主线启动组合。
