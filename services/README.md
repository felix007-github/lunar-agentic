# 后端项目

业务代码统一在 [Lunar API](lunar-api/README.md)：一个 FastAPI 应用、一个端口、一份依赖清单和 uv 环境。内部以模块维持职责和数据所有权，API 路由直接注册到同一个应用。

| 项目 | 职责 | 运行方式 |
| --- | --- | --- |
| [lunar-api](lunar-api/README.md) | 文档、Studio Agent、法律搜索、Loop 与评测 | `uv run --directory services/lunar-api lunar-api`，端口 8000 |
| [tools](tools/README.md) | MCP 接口与能力实现，当前提供只读合成法律资料检索 | `uv run --directory services/tools tools`，HTTP 4322；可选 stdio |
| [lunar-gateway](lunar-gateway/README.md) | 进程内模型 HTTP/SSE、显式配置辅助和实现指纹 | Python 库，发行名 `lunar-gateway`，导入 `lunar_gateway`，无端口 |

Lunar API 的四个模块位于同一个 `src/lunar_api` 命名空间：

| 模块 | 职责 | API 前缀 |
| --- | --- | --- |
| [documents](lunar-api/src/lunar_api/documents/README.md) | 文件、审阅案例、HTML 与聊天存储 | `/api/files`、`/api/review-cases` |
| [studio](lunar-api/src/lunar_api/studio/README.md) | 文档 Agent、摘要、修改提案、人工处理、检索和 Run | `/api/ai-editor` |
| [search](lunar-api/src/lunar_api/search/README.md) | 搜索会话、skill、LangGraph 与 checkpoint | `/api/legal` |
| [loop](lunar-api/src/lunar_api/loop/README.md) | 跨应用运行、固定评测、反馈改进、发布与记忆 | `/api/rsi` |

Studio 直接调用异步文档聊天适配器，Loop 直接调用搜索运行时和摘要执行器。Studio/Search 的持久 outbox 投递到进程内接收器，保留重试、幂等及事件前缀校验。模块不经本机 HTTP 互调，也不互相打开对方数据库。

Search 通过 MCP Client 使用 Tools，不导入 Tools 能力源码。Tools 保持独立进程与发行验收；模型 Gateway 库只提供传输，提示词、业务流程和发布决策留在 Lunar API。

统一开发入口为根目录 `pnpm dev:platform`，默认启动前端 5100、API 8000、Tools 4322。业务数据默认位于仓库根 Git 忽略的 `data/{documents,studio,search,loop}`，显式数据根可强隔离。本机数据已集中，旧四个服务目录已清理，原始数据与配置另存已验证压缩备份于 `data/backups/`；清理独立于保留源文件的迁移器。配置、数据迁移、测试和独立启动见[服务开发说明](../docs/development/services.md)。DEX API 位于[实验区](../experiments/dex/api/README.md)，不进入主线启动组合。
