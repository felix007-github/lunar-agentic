# 架构与模块边界

这是面向个人学习的 Agent 工作平台。Studio 与法律搜索 共用一个 React 前端；业务后端合成一个模块化 FastAPI 应用 `services/lunar-api`。默认部署单元为前端、Lunar API 和独立 MCP Tools。模型传输库 `services/lunar-gateway` 在业务进程内导入。

## 目录与所有权

| 目录 | 负责内容 |
| --- | --- |
| `frontend/src/app` | 公共导航、路由与页面装配 |
| `frontend/src/{pages,layouts}` | 路由页面、页面框架与面板布局 |
| `frontend/src/{components,hooks}` | UI 展示与 React 生命周期、交互协调 |
| `frontend/src/{services,store,types,models,utils}` | 服务访问、界面状态、类型、记录处理与辅助函数 |
| `frontend/src/assets` | 字体及 `assets/styles` 下的全局与页面样式 |
| `frontend/src/editor` | 产品编辑器装配、插件、源码事务与投影 |
| `services/lunar-api/src/lunar_api/documents` | 文件、审阅案例、保存 HTML 和聊天记录 |
| `services/lunar-api/src/lunar_api/studio` | 文档任务、提案、人工处理、检索与运行日志 |
| `services/lunar-api/src/lunar_api/search` | 法律搜索会话、skill、LangGraph、checkpoint 与 MCP Client |
| `services/lunar-api/src/lunar_api/flows` | 对话流程和运行日志的只读查询，不持有数据库或模型 |
| `services/lunar-api/src/lunar_api/citations` | HTML 引用候选识别、人工审核与导出；复用 Search 模型配置和数据根 |
| `services/tools` | MCP 协议入口、只读资料检索与能力身份 |
| `services/lunar-gateway` | HTTP/SSE 模型传输、显式响应策略与实现指纹 |
| `contracts` | 编辑与运行契约 |
| `experiments/dex` | 独立实验，不作为主线依赖 |

前端按技术职责分类，不设置 `features/`、`modules/` 或平行的 Studio／Search 源码树；统一 `@/` 指向 `src/`，具体放置规则见[源码说明](../frontend/src/README.md)。

Lunar API 使用一个 `pyproject.toml`、`uv.lock`、`.venv`、生产入口与 `lunar_api` 命名空间。业务路由及只读流程查询注册到同一个 FastAPI 应用；根层统一配置、HTTP 策略、依赖与生命周期。模块测试工厂用于隔离验证，生产启动只使用 `lunar_api.app:create_app`。

## 调用关系

```mermaid
flowchart LR
    Web["统一 React 前端 :5100"] --> API["Lunar API :8000"]
    subgraph Business["同一 Python 进程"]
        API --> Documents["documents：文件与聊天"]
        API --> Studio["studio：文档任务"]
        API --> Search["search：搜索 Agent"]
        Studio -->|"本地异步 ChatStore"| Documents
        Studio --> Gateway["lunar_gateway 库"]
        Search --> Gateway
    end
    Search -->|"MCP Client"| Tools["Tools :4322/mcp"]
    Gateway --> Model["外部模型 Gateway"]
```

模块协作使用注入的对象和方法。原文档聊天 HTTP 适配已换成本地 ChatStore，使用 `to_thread` 隔离同步 SQLite/文件操作；取消时等待已开始的数据库操作退出，保留聊天轮次锁的有效范围。搜索通过公开业务接口执行，版本与幂等校验保留。

只有外部能力仍跨协议调用：Search 经 MCP 使用 Tools，模型经 `lunar_gateway` 请求外部 Gateway；可选检索配置仍可连接 Embedding/Qdrant。Tools 的 MCP 接口和 `capabilities/legal` 位于同一个独立服务内部，业务后端不安装其能力实现。

## 数据与生命周期

业务数据默认集中在仓库根 Git 忽略的 `data/{documents,studio,search}`。各模块保留数据所有权，通过接口协作，不直接读取另一模块的私有表。显式 `DATA_DIR`、CLI `--data-dir` 或启动器绝对路径 `--data-root` 选择另一份强隔离根；显式相对路径仍以 API 项目目录解析，模板 `../../data` 指向仓库根。发行包找不到源码仓库时默认使用工作目录下的 `data/`。

没有显式总根时，统一根的三个模块目录全部存在后，默认读取优先于旧路径发现；不完整时旧配置和旧数据发现只作迁移前兜底。迁移器复制既有数据、保留源，并将 API `.env` 固定到统一根；验证备份后单独执行旧布局清理。本机已完成数据集中及旧布局清理，原始数据和配置的已验证压缩备份位于 `data/backups/`。独有演示数据与浏览器评测证据归档在 `data/demos/` 和 `data/reports/`。纯测试缓存不属于迁移范围。

| 模块 | 持久内容 |
| --- | --- |
| documents | `lunar-agent.db`：文件、案例与聊天元数据；`files/`：内容文件 |
| studio | `runs.sqlite3`：Run 与请求缓存；`retrieval.db`：向量缓存和索引发布记录 |
| search | `search.sqlite3`：会话、skill 与执行；`checkpoints.sqlite3`：可恢复图进度 |
| citations | Search 数据根内的 `citations.sqlite3`：HTML、所属法律会话、候选、审核决定与识别进度 |

Studio 和 Search 分别保存业务结果，不再建立 RSI outbox 或后台投递任务。对话流程与任务运行继续提供 `/api/flows`，通过模块方法读取 Search 和 Studio 已保存的步骤与日志，不调用模型、不建立新的投影数据库。原 RSI 数据与备份保留但不会随启动加载。

根生命周期统一启动和关闭后台任务、共享 HTTP client 与检索上传任务。当前按单实例运行；内存锁和后台 worker 不支持多个 uvicorn worker 同时操作一份数据。

## 执行、人工处理与恢复

[Agent Run v1](../contracts/agent-run-v1/README.md) 继续统一展示 Studio 与搜索任务，搜索原始轨迹与 LangGraph checkpoint 仍归 Search 所有。Studio 使用 `studio-workflow`：同文档与 turn 是一个根 Run，并行摘要分块与 reduce 是步骤；浏览器仍规划分块，后端重启将未完成运行标记中断，不提供 Studio checkpoint 续跑。

模型提案等待人工处理。接受、拒绝与自动失效分别记录；接受只证明编辑器已校验并应用到 SourceDocument，HTML 持久化由单独保存操作完成。执行详情不应用历史提案。聊天历史保存 runId，重新打开页面可定位原运行。

Search 使用 LangGraph 与 SQLite checkpoint。准备快照后的搜索可以显式恢复，已提交节点不重跑；模型响应尚未提交的节点可能重做。理解阶段在图外，准备前中断不能恢复。checkpoint 和业务库分别提交，恢复逻辑负责幂等补交终态。

模型、实现或 Tools 资料身份变化后，旧执行进度不能直接沿用；历史指纹保持原值。Tools manifest 绑定其实际实现与保序资料，Search 在执行与恢复边界复核身份，不回退到本地检索副本。

## 配置和开发边界

唯一业务配置入口是 `services/lunar-api/.env`。公共 `AI_*` 提供默认配置，`STUDIO_`、`SEARCH_` 覆盖对应角色；模型凭据留在服务端。`lunar_gateway` 保留不同角色的响应策略：Studio 的 UTF-16 限额和连接前重试，Search 的码点限额、非空校验与零传输重试。共享源码与依赖参与执行身份。

统一开发启动器只管理默认三个进程和端口，不安装依赖，不管理生产部署；DEX 保持独立。当前本机 Host/Origin 边界不构成账号、租户或远程部署鉴权。安装、端口、配置和测试见[服务开发说明](development/services.md)。

## 旧路径与后续拆分

| 原业务项目 | 当前模块 |
| --- | --- |
| `services/core-service` | `services/lunar-api/src/lunar_api/documents` |
| `services/orchestrator` | `services/lunar-api/src/lunar_api/studio` |
| `services/legal-search` | `services/lunar-api/src/lunar_api/search` |

旧四个项目目录已从本机清理，包括其旧环境、缓存和重复数据。迁移器本身保留源文件，本机清理是在另行验证 `data/backups/` 压缩备份后执行的独立操作。日常数据入口为统一根或显式隔离根，模型配置来自统一 API `.env`。历史文档中的旧路径属于记录时的结构。

后续只有出现独立扩缩、权限隔离或不同部署节奏的实际需求，再评估把某个模块变回服务。当前保留清晰的模块端口、独立数据所有权与外部 MCP 边界，继续在同一业务进程内学习和演进。
