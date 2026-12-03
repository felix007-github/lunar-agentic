# 架构与模块边界

这是面向个人学习的 Agent 工作平台。Studio、法律搜索与 HTML 引用标注共用一个 React 前端；后端保持**两个服务和一个进程内共享库**，业务采用模块化单体。

## 运行单元与划分依据

| 项目 | 类型 | 职责 | 默认运行方式 |
| --- | --- | --- | --- |
| `services/lunar-api` | 业务服务 | 文档、AI 编辑、法律搜索、引用标注与流程查询 | 单个 FastAPI 进程，8000 |
| `services/tools` | MCP 能力服务 | 只读资料检索、原文读取及能力身份 | 独立进程，HTTP 4322；支持 stdio |
| `services/lunar-gateway` | Python 共享库 | 模型 HTTP/SSE、响应策略、显式配置加载与实现指纹 | 由 API 进程导入，无独立端口 |

React 开发服务器默认 5100，因此全平台开发组合共三个进程：前端、Lunar API、Tools。仅使用 Studio 时可省略 Tools。外部模型 Gateway 和可选的 Embedding/Qdrant 属于外部依赖，`lunar-gateway` 指的是本仓库中的客户端库。

- 文档、Studio、Search、Citations 围绕文件、会话和运行记录协作，Search 与 Citations 还共用会话锁和跨库事务。保留在同一业务进程，便于维护现有数据一致性与执行生命周期。
- Tools 当前只有十条固定合成法律资料，独立边界的价值在于 MCP 协议验证、独立发行及其他客户端复用；当前选择保留该边界。
- Gateway 库集中模型传输和响应策略，提示词、业务编排、数据与会话留在 Lunar API。库本身不提供 HTTP 服务或独立任务调度。

documents、studio、search、citations 是四个进程内业务模块；Flows 是只读查询层，application 是跨模块编排层，common 是公共基础层。这些目录共同组成一个业务服务。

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
| `services/lunar-api/src/lunar_api/citations` | HTML 引用识别、自动标注、预览与导出；提供只读正文接口，复用 Search 模型配置和数据根 |
| `services/lunar-api/src/lunar_api/application` | 跨模块会话与文件关联、事务编排，由根应用创建并注入业务模块 |
| `services/lunar-api/src/lunar_api/common` | 公共错误、协议、并发、线程卸载、SQLite 事务工具及不可变文本快照契约 |
| `services/tools` | MCP 协议入口、只读资料检索与能力身份 |
| `services/lunar-gateway` | HTTP/SSE 模型传输、显式响应策略与实现指纹 |
| `contracts` | 编辑与运行契约 |
| `experiments/dex` | 独立实验，不作为主线依赖 |

前端按技术职责分类，不设置 `features/`、`modules/` 或平行的 Studio／Search 源码树；统一 `@/` 指向 `src/`，具体放置规则见[源码说明](../frontend/src/README.md)。

Lunar API 使用一个 `pyproject.toml`、`uv.lock`、`.venv`、生产入口与 `lunar_api` 命名空间。业务路由及只读流程查询注册到同一个 FastAPI 应用；根层统一配置、HTTP 策略、依赖与生命周期。模块测试工厂用于隔离验证，生产启动只使用 `lunar_api.app:create_app`。

Documents、Studio 与 Search 的资源装配和路由注册入口统一位于各自的 `module.py`。Search 的 `api/routes.py` 处理 HTTP 契约，`services/` 承载 Agent、问答和恢复逻辑，`runtime.py` 维护执行身份，`ports.py` 声明注入接口；`app.py` 仅供隔离模块测试使用。Citations 和 Flows 保留当前较小的路由与服务结构。

## 调用关系

```mermaid
flowchart LR
    Web["统一 React 前端 :5100"] --> API
    subgraph Business["Lunar API 进程 :8000"]
        API["FastAPI 统一入口"]
        API --> Documents["documents：文件与聊天"]
        API --> Studio["studio：文档任务"]
        API --> Search["search：搜索 Agent"]
        API --> Citations["citations：HTML 自动标注"]
        API --> Flows["flows：只读流程查询"]
        Flows -->|"读取运行记录"| Studio
        Flows -->|"读取执行记录"| Search
        API --> Conversations["application：跨模块会话编排"]
        Conversations -->|"同一事务"| Search
        Conversations -->|"同一事务"| Citations
        Search -->|"注入只读文档接口"| Citations
        Studio -->|"本地异步 ChatStore"| Documents
        Studio --> Gateway["lunar_gateway：进程内共享库"]
        Search --> Gateway
        Citations -->|"复用 Search 模型适配"| Gateway
    end
    Search -->|"MCP Client"| Tools["独立 MCP Tools :4322/mcp"]
    Gateway -->|"HTTP/SSE"| Model["外部模型 Gateway"]
```

模块协作使用注入的对象和方法。Studio 的文档聊天适配器与 Search、Citations 复用公共 `run_blocking`，卸载各自链路中的同步存储工作；Search/Citations 的 HTML 解析也在线程中执行。Studio Run 日志仍有同步调用，不能将该封装理解为覆盖所有持久化路径。取消时等待已开始的数据库操作退出，保留会话或轮次锁的有效范围。搜索执行继续校验版本与幂等身份。

根应用创建跨模块 `ConversationService`，将它与同一组会话锁注入 Search，并供 Citations 使用；Search 不创建应用层协调器。Citations 的 `CitationDocumentReader` 在模块内部读取所属会话的文档并解析 HTML，对外只返回文件信息、版本和不可变文本块。Search 通过 `DocumentReader` 接口消费该快照，不导入 Citations 的仓储或 HTML 解析实现。只读适配器的实现指纹参与执行身份，解析方式变化后不会沿用不兼容的旧进度。

Search 按会话互斥；模型调用容量由 `SEARCH_MODEL_CONCURRENCY` 单独控制，默认 2、范围 1—64，并与 Citations 共享。等待模型容量不会锁住其他会话的元数据操作。这些锁与限流都属于单进程资源。

只有外部能力仍跨协议调用：Search 经 MCP 使用 Tools，模型经 `lunar_gateway` 请求外部 Gateway；可选检索配置仍可连接 Embedding/Qdrant。Tools 的 MCP 接口和 `capabilities/legal` 位于同一个独立服务内部，业务后端不安装其能力实现。

## 数据与生命周期

业务数据默认集中在仓库根 Git 忽略的 `data/{documents,studio,search}`。各模块保留数据所有权，通过接口协作，不直接读取另一模块的私有表。显式 `DATA_DIR`、CLI `--data-dir` 或启动器绝对路径 `--data-root` 选择另一份强隔离根；显式相对路径仍以 API 项目目录解析，模板 `../../data` 指向仓库根。发行包找不到源码仓库时默认使用工作目录下的 `data/`。

没有显式总根时，统一根的三个模块目录全部存在后，默认读取优先于旧路径发现；不完整时旧配置和旧数据发现只作迁移前兜底。迁移器复制既有数据、保留源，并将 API `.env` 固定到统一根；验证备份后单独执行旧布局清理。本机已完成数据集中及旧布局清理，原始数据和配置的已验证压缩备份位于 `data/backups/`。独有演示数据与浏览器评测证据归档在 `data/demos/` 和 `data/reports/`。纯测试缓存不属于迁移范围。

| 模块 | 持久内容 |
| --- | --- |
| documents | `lunar-agent.db`：文件、案例与聊天元数据；`files/`：内容文件 |
| studio | `runs.sqlite3`：Run 与请求缓存；`retrieval.db`：向量缓存和索引发布记录 |
| search | `search.sqlite3`：会话、skill 与执行；`checkpoints.sqlite3`：可恢复图进度 |
| citations | Search 数据根内的 `citations.sqlite3`：HTML、所属法律会话、自动标注结果与识别进度 |
| flows | 无独立数据库，读取 Studio 和 Search 已保存的记录 |

四个业务模块使用 `documents/`、`studio/`、`search/` 三个数据分区；Citations 数据库的物理位置在 Search 分区，数据仍归 Citations 模块管理。数据分区、业务模块与部署进程分别定义。

法律对话页面先上传 HTML，再显式调用分析接口；后端校验引用位置后一次性接受并保存标注，聊天提供查看和下载入口，无需人工确认。单独调用上传 API 只保存文档，不会启动后台分析。上传并关联会话、从文件建立会话、删除会话并解除文件关联，由应用层使用同一个 SQLite 附加数据库事务提交或回滚。各模块通过自己的仓储方法读写所属表，服务和数据文件位置不变。

删除法律会话清理 `search.sqlite3` 中的会话、消息、执行和恢复元数据，解除附件关联；已上传 HTML 及 `checkpoints.sqlite3` 中的图进度保留。删除文档审阅案例会级联删除 Documents 聊天，但不会自动删除独立的 Studio Run 历史。

Studio 和 Search 分别保存业务结果，不再建立 RSI outbox 或后台投递任务。Search 会话仍保留上下文和已确认用户要求的记忆，属于会话数据；已移除的 RSI 记忆治理、学习和发布是另一套历史流程。对话流程与任务运行继续提供 `/api/flows`，通过模块方法读取 Search 和 Studio 已保存的步骤与日志，不调用模型、不建立新的投影数据库。原 RSI 数据与备份保留但不会随启动加载。

根生命周期统一启动和关闭后台任务、共享 HTTP client 与检索上传任务。当前按单实例运行；内存锁和后台 worker 不支持多个 uvicorn worker 同时操作一份数据。

## 执行、人工处理与恢复

[Agent Run v1](../contracts/agent-run-v1/README.md) 继续统一展示 Studio 与搜索任务，搜索原始轨迹与 LangGraph checkpoint 仍归 Search 所有。Studio 使用 `studio-workflow`：同文档与 turn 是一个根 Run，并行摘要分块与 reduce 是步骤；浏览器仍规划分块，后端重启将未完成运行标记中断，不提供 Studio checkpoint 续跑。

模型提案等待人工处理。接受、拒绝与自动失效分别记录；接受只证明编辑器已校验并应用到 SourceDocument，HTML 持久化由单独保存操作完成。执行详情不应用历史提案。聊天历史保存 runId，重新打开页面可定位原运行。

Search 使用 LangGraph 与 SQLite checkpoint。准备快照后的搜索可以显式恢复，已提交节点不重跑；模型响应尚未提交的节点可能重做。理解阶段在图外，准备前中断不能恢复。checkpoint 和业务库分别提交，恢复逻辑负责幂等补交终态。

模型、实现或 Tools 资料身份变化后，旧执行进度不能直接沿用；历史指纹保持原值。Tools manifest 绑定其实际实现与保序资料，Search 在执行与恢复边界复核身份，不回退到本地检索副本。

## 配置和开发边界

唯一业务配置入口是 `services/lunar-api/.env`。公共 `AI_*` 提供默认配置，`STUDIO_`、`SEARCH_` 覆盖对应角色；模型凭据留在服务端。`lunar_gateway` 保留不同角色的响应策略：Studio 的 UTF-16 限额和连接前重试，Search 的码点限额、非空校验与零传输重试。共享源码与依赖参与执行身份。

统一开发启动器只管理默认三个进程和端口，不安装依赖，不管理生产部署；DEX 保持独立。当前本机 Host/Origin 边界不构成账号、租户或远程部署鉴权。安装、端口、配置和测试见[服务开发说明](development/services.md)。

## 历史路径与演进条件

| 原业务项目 | 当前模块 |
| --- | --- |
| `services/core-service` | `services/lunar-api/src/lunar_api/documents` |
| `services/orchestrator` | `services/lunar-api/src/lunar_api/studio` |
| `services/legal-search` | `services/lunar-api/src/lunar_api/search` |

旧四个项目目录已从本机清理，包括其旧环境、缓存和重复数据。迁移器本身保留源文件，本机清理是在另行验证 `data/backups/` 压缩备份后执行的独立操作。日常数据入口为统一根或显式隔离根，模型配置来自统一 API `.env`。历史文档中的旧路径属于记录时的结构。

当前继续保持两个后端服务和一个进程内共享库。后续出现明确的独立资源与扩缩需求、权限隔离需求或独立发布节奏时，再评估拆分业务模块；届时需要同时设计数据所有权、跨进程一致性、锁与任务生命周期。现有 SQLite、内存锁和任务调度仍按单实例运行。

当前安装和启动命令见[服务开发说明](development/services.md)，各模块的 HTTP 契约与数据规则见 [Lunar API](../services/lunar-api/README.md)。早期服务拆分、旧端口及验收数字保留在[历史阶段记录](SERVICES_ARCHITECTURE_PROGRESS.md)，用于追溯过程。
