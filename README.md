# Lunar Agentic

以统一 Agent 工作平台为方向的个人学习项目。Data Bank 统一管理文档和检索资料，Studio 提供文档审阅与 AI 编辑，Assistant 提供资料检索与会话恢复；对话内支持上传 HTML、AI 引用识别、自动标注与导出，附件保留在会话中。各业务共用一个 React 前端。

后端保持**两个服务和一个进程内共享库**：业务服务 [Lunar API](services/lunar-api/README.md)、能力服务 [MCP Tools](services/tools/README.md)，以及模型传输库 [Lunar Gateway](services/lunar-gateway/README.md)。Lunar API 采用模块化单体，documents、studio、search、citations 四个业务模块在同一 Python 环境和进程内协作。

默认开发组合共三个应用进程：前端 **5100**、Lunar API **8000**、MCP Tools **4322**；PostgreSQL 是单独管理的数据基础设施，不改变业务服务划分。Gateway 库由 API 导入，无需启动。Tools 生产默认资料目录为空，原合成示例仅用于测试；独立边界用于 MCP 接入、独立发行和其他客户端复用。DEX 留在独立实验区。

## 应用入口

| 应用 | 用途 | 前端页面 |
| --- | --- | --- |
| [Data Bank](docs/DATA_BANK.md) | 登录用户共享资料库，PDF/HTML 按审阅组展示；归属用户或当前管理员可管理 | [Data Bank](http://127.0.0.1:5100/files-center) |
| [Assistant](services/lunar-api/src/lunar_api/search/README.md) | 法律资料检索、附件问答、引用与会话恢复 | [Assistant](http://127.0.0.1:5100/search) |
| [引用标注](services/lunar-api/src/lunar_api/citations/README.md) | 上传 HTML、AI 识别引用、自动标注并导出 | [法律对话](http://127.0.0.1:5100/search) |

Studio 与法律搜索的关键步骤写入[结构化执行日志](docs/development/services.md#执行日志)，可按 `requestId` 或 `runId` 查询。Search 保存会话上下文与恢复进度，Studio 保留 [Agent Run v1](contracts/agent-run-v1/README.md) 记录。接受文档提案表示已应用到编辑器，文件保存另行记录。

## 安装与启动

准备 Git、uv、Python 3.12+、Node.js 22.13+ 和 pnpm 11.1.3，在仓库根目录执行：

```powershell
uv run --locked scripts/setup.py
```

macOS/Linux 自动链接本机 PostgreSQL（macOS 优先 Homebrew `postgresql@18`），Windows 下载项目独立运行时；运行文件和数据均不进入 Git：

```powershell
uv run scripts/postgres.py install
uv run scripts/postgres.py init
```

本机已有数据已迁移到 PostgreSQL。新工作副本完成初始化后写入连接配置，再启动 API：

```powershell
uv run scripts/postgres.py configure
uv run lunar-dev
```

其他平台可自行准备 PostgreSQL 并在服务端设置 `DATABASE_URL`。正式 API 必须配置 PostgreSQL，缺失或不可用时会明确报错。本地 PostgreSQL 默认为 `127.0.0.1:55432`；日常 `uv run lunar-dev` 在将启动 API 且数据库配置与本项目记录一致时自动确保它已启动，`--check` 不启动数据库，远程或其他 PostgreSQL 实例不由它启停。退出启动器只停止本次应用进程，保留 PG；仍可用 `uv run scripts/postgres.py start` 独立管理。

整站从仓库根目录运行 `uv run lunar-dev`，由 `scripts/dev.py` 启动各应用进程。

`setup.py` 同步 Python 项目的锁定依赖，并在 `frontend/` 和 `experiments/dex/web/` 按各自的 `pnpm-lock.yaml` 安装前端依赖。本仓 Git 工作副本的非 CI/production 环境也会安装本地 pre-commit。它不创建 `.env` 或模型凭据；PostgreSQL 配置由后续 `configure` 写入，模型设置需参考 [API 配置模板](services/lunar-api/.env.example) 另行提供。启动器使用已有环境，统一端口和公开地址，退出时清理本次创建的应用进程。

也可分别启动，每条命令使用独立终端：

```powershell
pnpm --dir frontend dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/tools tools
```

只用 Studio 时可通过 `uv run lunar-dev --profile studio` 省略 Tools。Assistant 的法律资料检索使用默认组合启动的 Tools。检查端口、隔离数据和自定义端口见[服务开发说明](docs/development/services.md)。

## 用户与登录

未登录访问业务页面会进入 `/login`。本地通过 `uv run lunar-dev` 启动且尚无账号时，会初始化管理员 **`admin` / `Abc123`**，沿用现有工作区数据；已有任何账号时不会新增或重置默认账号。可用 `uv run lunar-dev --no-local-admin` 关闭该初始化。未启用初始化的空库，首个自行注册账号成为管理员；后续账号私有工作区从空开始，但可浏览和下载共享 Data Bank。资料管理限归属用户或当前管理员；聊天、引用标注、运行记录与原编辑工作区仍按用户私有，管理员不因管理资料而获得他人私聊读取权。

自行注册、创建账号和改密的密码仍需 10—128 个字符；六位默认密码仅用于上述本地初始化，登录后仍经过正常认证。开关及已有账号的处理见 [本地默认管理员](services/lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。登录使用 HttpOnly Cookie 和数据库中的会话摘要，固定有效期默认 12 小时。退出撤销当前会话，改密撤销其他会话，停用或变更角色撤销该账号全部会话。业务 API、流式接口、下载和 API 文档由后端认证；账号管理与改密在事务内复验当前会话和权限，用户工作区初始化后也会再次认证。前端在账号切换时清理旧状态，并拒绝迟到的旧请求结果。

公开健康检查、注册状态、注册、登录和退出的范围，以及账号规则、配置和实现边界，见 [Auth 说明](services/lunar-api/src/lunar_api/auth/README.md)；前后端职责见[架构说明](docs/ARCHITECTURE.md)。

## 清理依赖与缓存

```powershell
uv run lunar-clean                         # 预览缓存和构建产物
uv run lunar-clean --apply                 # 删除缓存和构建产物
uv run lunar-clean --deps --apply          # 同时删除 node_modules 和 .venv
uv run lunar-clean --all --apply           # 依赖 + 缓存 + 构建产物
uv run lunar-clean --global --apply --yes  # 另清 pnpm store、uv cache 和浏览器下载
```

`data/`、`.git/`、`outputs/` 和 `.env` 永远不会被删除。删除依赖前请先停止平台；检测到 8000/5100/4322 被占用时脚本会拒绝 `--deps`（可用 `--force` 跳过）。等价入口是 `uv run --no-sync scripts/clean.py`。

## 代码地图

```text
lunar-agentic/
├── frontend/                         一个 React 应用，Studio / Search 共用壳层
├── services/
│   ├── lunar-api/                    唯一业务 FastAPI 项目、uv 环境与入口
│   │   └── src/lunar_api/
│   │       ├── documents/            文件、审阅案例与聊天持久化
│   │       ├── studio/               文档 AI、提案、检索和运行记录
│   │       ├── search/               法律搜索 Agent、LangGraph 与 checkpoint
│   │       ├── citations/            HTML 引用识别、自动标注和只读正文接口
│   │       ├── auth/                 用户、密码哈希与服务端登录会话
│   │       ├── tenancy.py            按用户分派业务资源、数据库与文件目录
│   │       ├── conversation_service.py  跨模块会话与文件关联事务
│   │       ├── storage/              PostgreSQL 连接池与事务
│   │       └── common/               协议、并发、线程卸载与共享契约
│   ├── tools/                        独立 MCP 服务，内部包含能力实现
│   └── lunar-gateway/                Python 模型 HTTP/SSE 库，无端口
├── data/                             内容文件、PostgreSQL 集群与备份（忽略）
├── .runtime/postgresql/              项目独立 PostgreSQL 运行文件（忽略）
├── contracts/                        编辑与运行契约
├── docs/                             当前说明、研究与历史归档
├── scripts/                          安装、开发启动与全仓检查
└── experiments/dex/                  独立 web / API 实验
```

模块职责、调用方向与存储边界见[架构说明](docs/ARCHITECTURE.md)，后端入口见 [services 总览](services/README.md)。[DEX](experiments/dex/README.md) 不进入默认主线启动组合。

## 配置与数据

统一配置入口为 `services/lunar-api/.env`，模板见 [.env.example](services/lunar-api/.env.example)。公共 `AI_*` 提供模型默认值，`STUDIO_`、`SEARCH_` 前缀可覆盖对应角色；浏览器只接收公开地址。`VITE_` 变量会进入前端产物，不用于凭据。

正式业务元数据与 Agent 检查点统一使用 PostgreSQL，必须设置 `DATABASE_URL`；默认基础前缀 `DATABASE_SCHEMA_PREFIX=lunar` 用于全局账号和原工作区，后续用户的业务前缀由服务端独立分配。源文件及业务表保留各用户归属，Data Bank 在授权后聚合共享资料，原私有案例、Studio、Search、Citations、检索缓存与检查点保持用户隔离。运行、维护和数据库测试统一使用 PostgreSQL，已移除 SQLite 存储实现、驱动和兼容分支。缺少配置或连接失败会明确报错。

源码仓库的默认文件数据根为 Git 忽略的 `data/`；原工作区 PDF/HTML 仍在 `data/documents/files/`，后续用户分别位于 `data/users/<用户 ID>/documents/files/`。相对 `DATA_DIR` 以 `services/lunar-api` 为基准，模板中的 `../../data` 指向仓库根目录。`DATA_DIR`、`--data-dir` 或启动器的 `--data-root` 选择整个实例的本地文件根，不会切换 PostgreSQL；每个用户的 Documents 文件根都会与其数据库绑定。独立实例验收还需独立数据库或基础前缀及匹配初始化，不能任意切换已有库的文件目录。

迁移前的 SQLite 快照、校验报告和退役工具代码仅保存在 Git 忽略的 `data/backups/` 中，运行目录不再保留旧库。项目本地集群和连接配置位于 `data/postgres/`，凭据不提交。初始化、日常启停和备份说明见 [Lunar API](services/lunar-api/README.md#配置与数据)。

## 验证与资料

```powershell
uv run scripts/postgres.py test
uv run --directory services/lunar-gateway pytest -q
uv run --directory services/tools python -m unittest discover -s tests -q
uv run --locked pre-commit run --all-files
```

`postgres.py init` 同时准备独立的 `lunar_agentic_test`。`postgres.py test` 将 `TEST_DATABASE_URL` 指向该测试库，并为测试子进程清空 `DATABASE_URL` 后运行 API 全量 pytest，避免读取已配置的业务库；数据库测试另外使用随机 schema。pre-commit 的 API 测试也走这个完整 PG 入口，需先安装和初始化项目实例，已有实例会按需启动。数据库用例需要可用的隔离 PostgreSQL 测试库；钩子检查也不代替全部浏览器与发行产物验证。完整入口见[服务开发说明](docs/development/services.md)与[前端说明](docs/development/frontend.md)。[文档导航](docs/README.md)区分当前说明、设计参考与历史证据；归档中的路径和测试数量只描述记录时的版本。
