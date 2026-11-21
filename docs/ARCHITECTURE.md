# 架构与模块边界

这是面向个人学习的 Agent 工作平台。Studio 与 Loop 共用一个 React 前端；业务后端合成一个模块化 FastAPI 应用 `services/lunar-api`。默认部署单元为前端、Lunar API 和独立 MCP Tools。模型传输库 `services/lunar-gateway` 在业务进程内导入。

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
| `services/lunar-api/src/lunar_api/loop` | Run 投影、固定评测、反馈改进、验证、发布与记忆 |
| `services/tools` | MCP 协议入口、只读资料检索与能力身份 |
| `services/lunar-gateway` | HTTP/SSE 模型传输、显式响应策略与实现指纹 |
| `contracts` | 编辑、运行、评测契约与固定合成数据集 |
| `experiments/dex` | 独立实验，不作为主线依赖 |

前端按技术职责分类，不设置 `features/`、`modules/` 或平行的 Studio／Loop 源码树；统一 `@/` 指向 `src/`，具体放置规则见[源码说明](../frontend/src/README.md)。

Lunar API 使用一个 `pyproject.toml`、`uv.lock`、`.venv`、生产入口与 `lunar_api` 命名空间。四组路由注册到同一个 FastAPI 应用；根层统一配置、HTTP 策略、依赖与生命周期。模块测试工厂用于隔离验证，生产启动只使用 `lunar_api.app:create_app`。

## 调用关系

```mermaid
flowchart LR
    Web["统一 React 前端 :5100"] --> API["Lunar API :8000"]
    subgraph Business["同一 Python 进程"]
        API --> Documents["documents：文件与聊天"]
        API --> Studio["studio：文档任务"]
        API --> Search["search：搜索 Agent"]
        API --> Loop["loop：观察与改进"]
        Studio -->|"本地异步 ChatStore"| Documents
        Studio -->|"持久 outbox / 本地 sink"| Loop
        Search -->|"持久事件 / 本地 sink"| Loop
        Loop -->|"验证、重放与发布端口"| Search
        Loop -->|"本地摘要执行器"| Studio
        Studio --> Gateway["lunar_gateway 库"]
        Search --> Gateway
        Loop --> Gateway
    end
    Search -->|"MCP Client"| Tools["Tools :4322/mcp"]
    Gateway --> Model["外部模型 Gateway"]
```

模块协作使用注入的对象和方法。原文档聊天 HTTP 适配已换成本地 ChatStore，使用 `to_thread` 隔离同步 SQLite/文件操作；取消时等待已开始的数据库操作退出，保留聊天轮次锁的有效范围。原搜索执行/发布接口和摘要评测 RPC 改为本地运行时端口，原业务归属、版本与幂等校验保留。

只有外部能力仍跨协议调用：Search 经 MCP 使用 Tools，模型经 `lunar_gateway` 请求外部 Gateway；可选检索配置仍可连接 Embedding/Qdrant。Tools 的 MCP 接口和 `capabilities/legal` 位于同一个独立服务内部，业务后端不安装其能力实现。

## 数据与生命周期

业务数据默认集中在仓库根 Git 忽略的 `data/{documents,studio,search,loop}`。各模块保留数据所有权，通过接口协作，不直接读取另一模块的私有表。显式 `DATA_DIR`、CLI `--data-dir` 或启动器绝对路径 `--data-root` 选择另一份强隔离根；显式相对路径仍以 API 项目目录解析，模板 `../../data` 指向仓库根。发行包找不到源码仓库时默认使用工作目录下的 `data/`。

没有显式总根时，统一根的四个模块目录全部存在后，默认读取优先于旧路径发现；不完整时旧配置和旧数据发现只作迁移前兜底。迁移器复制既有数据、保留源，并将 API `.env` 固定到统一根；验证备份后单独执行旧布局清理。本机已完成数据集中及旧布局清理，原始数据和配置的已验证压缩备份位于 `data/backups/`。独有演示数据与浏览器评测证据归档在 `data/demos/` 和 `data/reports/`，不并入主实验库；纯测试缓存不属于迁移范围。

| 模块 | 持久内容 |
| --- | --- |
| documents | `lunar-agent.db`：文件、案例与聊天元数据；`files/`：内容文件 |
| studio | `runs.sqlite3`：Run、请求缓存与 outbox；`retrieval.db`：向量缓存和索引发布记录 |
| search | `search.sqlite3`：会话、skill、执行与 outbox；`checkpoints.sqlite3`：可恢复图进度 |
| loop | `chat-state.sqlite3`：记忆、改进、审核、实验与跨应用运行投影 |

Studio/Search 先在自己的事务内保存业务结果与待投递记录，再调用进程内接收器。投递失败保留 outbox，重试依赖接收端的幂等与不可改写事件前缀规则；同进程不等于跨数据库原子提交。

根生命周期统一启动和关闭后台任务、共享 HTTP client 与检索上传任务。当前按单实例运行；内存锁和后台 worker 不支持多个 uvicorn worker 同时操作一份数据。

## 执行、人工处理与恢复

[Agent Run v1](../contracts/agent-run-v1/README.md) 统一 Studio 与搜索任务的展示，保留不同执行引擎。Studio 使用 `studio-workflow`：同文档与 turn 是一个根 Run，并行摘要分块与 reduce 是步骤；浏览器仍规划分块，后端重启将未完成运行标记中断，不提供 Studio checkpoint 续跑。

模型提案等待人工处理。接受、拒绝与自动失效分别记录；接受只证明编辑器已校验并应用到 SourceDocument，HTML 持久化由单独保存操作完成。Loop 不应用历史提案。聊天历史保存 runId，重新打开页面可定位原运行。

Search 使用 LangGraph 与 SQLite checkpoint。准备快照后的搜索可以显式恢复，已提交节点不重跑；模型响应尚未提交的节点可能重做。理解阶段在图外，准备前中断不能恢复。checkpoint 和业务库分别提交，恢复逻辑负责幂等补交终态。

模型、实现或 Tools 资料身份变化后，旧候选、验证与恢复不能直接沿用；历史指纹保持原值。Tools manifest 绑定其实际实现与保序资料，Search 在执行和发布边界复核身份，不回退到本地检索副本。

## 固定任务评测

[Agent Evaluation v1](../contracts/agent-evaluation-v1/README.md) 由 Loop 调度四题合成文档，直接调用 Studio 的 LocalExecutor，复用真实提示词、JSON/英文修复和 direct/map_reduce 模型调用。评测不会访问用户文档、创建用户 Run、应用提案或发布策略。

数据集、检查规则、提示词、模型与策略在实验中冻结；预算预留、真实尝试、部分结果和身份检查保留。token 只用真实 usage，缺失为未知，费用不估算。机械检查结果不代表完整语义忠实性或统计显著性；不完整实验不产生改善结论。读取历史不调用模型，取消与重启保留证据且不自动重发模型。

## 配置和开发边界

唯一业务配置入口是 `services/lunar-api/.env`。公共 `AI_*` 提供默认配置，`STUDIO_`、`SEARCH_`、`LOOP_` 覆盖对应角色；模型凭据留在服务端。`lunar_gateway` 保留不同角色的响应策略：Studio 的 UTF-16 限额和连接前重试，Search/Loop 的码点限额、非空校验与零传输重试。共享源码与依赖参与执行身份。

统一开发启动器只管理默认三个进程和端口，不安装依赖，不管理生产部署；DEX 保持独立。当前本机 Host/Origin 边界不构成账号、租户或远程部署鉴权。安装、端口、配置和测试见[服务开发说明](development/services.md)。

## 旧路径与后续拆分

| 原业务项目 | 当前模块 |
| --- | --- |
| `services/core-service` | `services/lunar-api/src/lunar_api/documents` |
| `services/orchestrator` | `services/lunar-api/src/lunar_api/studio` |
| `services/legal-search` | `services/lunar-api/src/lunar_api/search` |
| `services/rsi-memory` | `services/lunar-api/src/lunar_api/loop` |

旧四个项目目录已从本机清理，包括其旧环境、缓存和重复数据。迁移器本身保留源文件，本机清理是在另行验证 `data/backups/` 压缩备份后执行的独立操作。日常数据入口为统一根或显式隔离根，模型配置来自统一 API `.env`。历史文档中的旧路径属于记录时的结构。

后续只有出现独立扩缩、权限隔离或不同部署节奏的实际需求，再评估把某个模块变回服务。当前保留清晰的模块端口、独立数据所有权与外部 MCP 边界，继续在同一业务进程内学习和演进。
