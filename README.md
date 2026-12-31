# Lunar Agentic

以统一 Agent 工作平台为方向的个人学习项目。Data Bank 统一管理资料，Studio 提供文档审阅与 AI 编辑，Assistant 提供资料检索、原文问答和 HTML 附件预览。各业务共用一个 React 前端。

后端分为两个服务：业务服务 [Lunar API](services/lunar-api/README.md) 负责权限、数据与业务流程；[Lunar AI](services/lunar-ai/README.md) 负责模型调用、Agent 推理、RAG 与编辑提案。前端继续只访问 API，文件与业务数据库由 API 管理。

默认开发组合包含前端 **5100**、Lunar API **8000** 和 Lunar AI **8100** 三个应用进程。PostgreSQL 单独管理。API 通过内部 RPC 将授权的资料快照交给 AI 检索和回答。模型 HTTP/SSE 实现位于 Lunar AI，DEX 留在独立实验区。

## 应用入口

| 应用 | 用途 | 前端页面 |
| --- | --- | --- |
| Dashboard | 查看合同到期和验收付款待办、处理记录及原文依据 | [Dashboard](http://127.0.0.1:5100/) |
| [Data Bank](docs/DATA_BANK.md) | 登录用户共享资料库，PDF 和 HTML 独立管理，归属用户或当前管理员可操作 | [Data Bank](http://127.0.0.1:5100/files-center) |
| [Assistant](services/lunar-api/docs/search.md) | Data Bank 检索、原文与附件问答、引用定位和历史对话 | [Assistant](http://127.0.0.1:5100/assistant) |

Studio 与 Assistant 的关键步骤写入结构化执行日志，可按 `requestId` 或 Studio 的 `runId` 查询。Assistant 保存对话历史与资料上下文。Studio 保留 Agent Run 记录，接受文档提案表示已应用到编辑器，文件保存另行记录。[结构化执行日志](docs/development/services.md#执行日志)、[Agent Run v1](contracts/agent-run-v1/README.md)

Data Bank 的通用问答使用授权正文统一索引，支持 BM25 与可选向量混合召回。精确资料定位、合同核对和私有附件路径保留。配置、索引生命周期及离线／真实供应商评测见 [Data Bank RAG](docs/DATA_BANK_RAG.md)。

### 处理合同到期事项

上传、同步或保存合同后，Lunar API 在后台按合同版本和识别规则版本计算风险。Dashboard 从 PostgreSQL 读取识别结果和处理状态，按当天日期计算到期提醒。识别完成前不显示旧版待办，页面显示「识别中」并自动更新。查看原文、分派或处理时会重新核对当前权限、版本和引文。

服务启动时和运行期间每分钟检查已发布合同的版本，补算缺失或过期的结果。识别在本机执行，不依赖模型、向量库或 Search 预建进度。

到期提醒采用明确的合同截止日，或能按原文起始日和计日方式唯一推算出的日期。仅在违约等条件成立时生效的日期不计入提醒。多个截止日互相冲突，或只写「有效期为一年」等无法确定最后一天的条款时，可在「到期日程」展开「到期日待核对」，点击条款查看原文。

1. 在 Dashboard 打开「合同到期」待办，核对到期日和原文。有文档编辑权限的用户可以为未分派的事项指定一位有编辑权限的在用账号。分派后，负责人或管理员可以改派、取消分派或处理。只读账号可以查看依据和处理记录。
2. 从到期前 7 天起，负责人在 Dashboard 的「我的到期提醒」中查看临期及逾期合同。其他工作台页面的 Dashboard 导航会显示提醒数量。提醒仅在站内展示。
3. 核实结果后选择「标记续签」或「标记终止」。该事项移入「已处理」，保留负责人、处理人、处理时间及原文摘录。操作只记录结果，不修改合同或生成新期限。

分派和处理按合同版本及原文依据保存。改派、取消分派、续签和终止都会核对负责人及分派时间。即使中途又分回同一人，旧页面提交的请求也会被拒绝，需要刷新后重新确认。当前版本可定位到 HTML 原句或 PDF 页码。合同更新后，旧记录保留摘录，新版本重新识别到期事项。

### 改派、取消分派与操作历史

负责人被停用或失去编辑权限后，管理员在 Dashboard 会看到「需改派」提醒。点击提醒可筛选相关待办，在详情中查看原因并改派。提醒覆盖所有未处理的到期事项，不受 7 天窗口限制。直接恢复账号和编辑权限会清除失效提醒，原分派保持不变。

到期事项的分派、改派、取消分派及处理结果提交后，或账号状态、角色及文档权限变化后，PostgreSQL 会通知各个 API 进程。工作台通过 SSE 接收变更类型，Dashboard 和侧栏按各自的登录权限重新查询。登录同一平台的不同设备都能收到更新，通知中不含账号、合同信息或正文。

支持 Web Locks 的浏览器中，同源工作台标签页共用一条提醒连接。其他浏览器只在前台连接。浏览器报告网络恢复时，正在等待重试的提醒连接会立即重连。如果只有应用连接中断，浏览器仍显示在线，前 30 次网络错误会按 1 秒间隔重试，之后逐步延长到最多 30 秒。服务端返回 503 等临时错误时会直接延长重试间隔。重连成功后，Dashboard 和侧栏会重新读取当前提醒，补上离线期间的变化。

在到期待办详情中点击「取消分派」并确认，负责人恢复为「未指定」。事项仍在待办中，可重新指定负责人。原负责人的到期提醒和管理员的需改派提醒随之移除。提交时会核对合同版本、原文依据、负责人及分派时间，避免旧页面误取消后来的一次分派。

点击 Dashboard 的「操作历史」可分页查看当前可见合同的操作记录。待办和已处理详情中的「本事项操作历史」只显示这份合同、该版本、该条依据的记录。只读账号也能查看。分派、改派、取消分派、续签、终止、核对、误报和撤销都会记录操作人和时间。改派保留前后负责人，取消分派保留原负责人，撤销保留被撤销的处理结果。历史不参与待办统计。

升级时仅补录已有的处理结果和最后一次负责人记录。旧系统已经覆盖的改派过程、已删除的处理和撤销无法补录。删除或取消发布的合同不会在 Dashboard 展示历史。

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

`setup.py` 同步 Python 项目的锁定依赖，并在 `frontend/` 和 `experiments/dex/web/` 按各自的 `pnpm-lock.yaml` 安装前端依赖。本仓 Git 工作副本的非 CI/production 环境也会安装本地 pre-commit。它不创建 `.env` 或模型凭据；PostgreSQL 配置由后续 `configure` 写入，模型设置需参考 [AI 配置模板](services/lunar-ai/.env.example) 另行提供。启动器使用已有环境，统一端口和公开地址，退出时清理本次创建的应用进程。

也可分别启动，每条命令使用独立终端：

```powershell
pnpm --dir frontend dev
uv run --directory services/lunar-api lunar-api
uv run --directory services/lunar-ai lunar-ai
```

Studio 与 Assistant 均使用 Lunar API 和 Lunar AI。检查端口、隔离数据和自定义端口见[服务开发说明](docs/development/services.md)。

单团队内网试点使用同源 HTTPS 入口，生产模式关闭公开注册。域名、证书、反向代理和首位管理员配置见[内网试点部署](docs/deployment/INTRANET_PILOT.md)。

## 用户与登录

未登录访问业务页面会进入 `/login`。本地通过 `uv run lunar-dev` 启动且尚无账号时，会初始化管理员 **`admin` / `Abc123`**，沿用现有工作区数据。已有账号时保留当前账号状态。可用 `uv run lunar-dev --no-local-admin` 关闭该初始化。本地未启用初始化时，空库首个自行注册账号成为管理员。生产账号由管理员开通。后续账号私有工作区从空开始，可以浏览和下载共享 Data Bank。资料管理限归属用户或当前管理员。聊天、附件、运行记录与编辑工作区按用户隔离。

自行注册、创建账号和改密的密码需 6—128 个字符。开关及已有账号的处理见 [本地默认管理员](services/lunar-api/docs/auth.md#本地默认管理员)。登录使用 HttpOnly Cookie 和数据库中的会话摘要，默认在 24 小时无用户操作后过期，有活动时续期。退出撤销当前会话，为当前账号改密撤销其他会话。管理员重置其他账号的密码、停用账号或变更角色都会撤销目标账号的全部会话。业务 API、流式接口、下载和 API 文档由后端认证。账号管理与改密在事务内复验当前会话和权限，用户工作区初始化后也会再次认证。前端在账号切换时清理旧状态，并拒绝迟到的旧请求结果。

公开健康检查、注册状态、注册、登录和退出的范围，以及账号规则、配置和实现边界，见 [Auth 说明](services/lunar-api/docs/auth.md)；前后端职责见[架构说明](docs/ARCHITECTURE.md)。

## 清理依赖与缓存

```powershell
uv run lunar-clean                         # 预览缓存和构建产物
uv run lunar-clean --apply                 # 删除缓存和构建产物
uv run lunar-clean --caches --apply        # 只删除缓存
uv run lunar-clean --build --apply         # 只删除构建产物
uv run lunar-clean --deps --apply          # 只删除 node_modules 和 .venv
uv run lunar-clean --all --apply           # 依赖 + 缓存 + 构建产物
uv run lunar-clean --global --apply --yes  # 另清 pnpm store、uv cache 和浏览器下载
```

`data/`、`.git/`、`outputs/` 和 `.env` 永远不会被删除。删除依赖前请先停止平台；检测到 8000/8100/5100 被占用时脚本会拒绝 `--deps`（可用 `--force` 跳过）。等价入口是 `uv run --no-sync scripts/clean.py`。

## 代码地图

```text
lunar-agentic/
├── frontend/                         一个 React 应用，Studio / Assistant 共用壳层
├── services/
│   ├── lunar-api/                    唯一业务 FastAPI 项目、uv 环境与入口
│   │   ├── src/lunar_api/
│   │   │   ├── app/                  应用启动、依赖装配和服务运行
│   │   │   ├── api/                  HTTP 路由、请求处理和流式响应
│   │   │   ├── schemas/              请求、响应模型与业务契约
│   │   │   ├── services/             用户、资料库、搜索和编辑等业务流程
│   │   │   ├── repositories/         业务数据持久化及查询
│   │   │   ├── integrations/         Lunar AI 内部 RPC 适配
│   │   │   ├── runtime/              资源装配、执行身份与用户工作区
│   │   │   ├── storage/              通用 PostgreSQL 基础设施与文档编辑锁通知
│   │   │   └── common/               公共基础能力与按业务分组的工具
│   │   └── tests/applications/       隔离测试应用工厂
│   └── lunar-ai/                     AI 推理与检索服务，8100
├── data/                             内容文件、PostgreSQL 集群与备份（忽略）
├── .runtime/postgresql/              项目独立 PostgreSQL 运行文件（忽略）
├── contracts/                        编辑与运行契约
├── docs/                             当前说明、研究与历史归档
├── scripts/                          安装、开发启动、文档与契约维护、全仓检查
└── experiments/dex/                  独立 web / API 实验
```

模块职责、调用方向与存储边界见[架构说明](docs/ARCHITECTURE.md)，后端入口见 [services 总览](services/README.md)。[DEX](experiments/dex/README.md) 不进入默认主线启动组合。

## 配置与数据

业务配置位于 `services/lunar-api/.env`，模板见 [API 配置](services/lunar-api/.env.example)；模型与向量服务配置集中到 `services/lunar-ai/.env`，模板见 [AI 配置](services/lunar-ai/.env.example)，兼容原 API 文件中的模型设置。AI 文件覆盖旧模型设置，进程环境最终覆盖；公共 `AI_*` 提供默认值，同层 `STUDIO_`、`SEARCH_` 覆盖对应角色。完整引用与优先级见 [AI 配置说明](services/lunar-ai/README.md#启动与配置)。浏览器只使用业务 API，`VITE_` 变量会进入前端产物，不用于凭据。

正式业务元数据使用 PostgreSQL，必须设置 `DATABASE_URL`。默认基础前缀 `DATABASE_SCHEMA_PREFIX=lunar` 用于全局账号和原工作区，后续用户的业务前缀由服务端独立分配。源文件及业务表保留各用户归属，Data Bank 在授权后聚合共享资料。私有案例、Studio、Assistant 会话与附件以及索引发布记录按用户隔离。运行、维护和数据库测试统一使用 PostgreSQL。缺少配置或连接失败会明确报错。

源码仓库的默认文件数据根为 Git 忽略的 `data/`；原工作区 PDF/HTML 仍在 `data/documents/files/`，后续用户分别位于 `data/users/<用户 ID>/documents/files/`。相对 `DATA_DIR` 以 `services/lunar-api` 为基准，模板中的 `../../data` 指向仓库根目录。`DATA_DIR`、`--data-dir` 或启动器的 `--data-root` 选择整个实例的本地文件根，不会切换 PostgreSQL；每个用户的 Documents 文件根都会与其数据库绑定。独立实例验收还需独立数据库或基础前缀及匹配初始化，不能任意切换已有库的文件目录。

迁移前的 SQLite 快照、校验报告和退役工具代码仅保存在 Git 忽略的 `data/backups/` 中，运行目录不再保留旧库。项目本地集群和连接配置位于 `data/postgres/`，凭据不提交。初始化、日常启停和备份说明见 [Lunar API](services/lunar-api/README.md#配置与数据)。

## 验证与资料

```powershell
uv run scripts/postgres.py test
uv run --directory services/lunar-ai pytest -q
uv run --locked pre-commit run --all-files
```

`postgres.py init` 同时准备独立的 `lunar_agentic_test`。`postgres.py test` 将 `TEST_DATABASE_URL` 指向该测试库，并为测试子进程清空 `DATABASE_URL` 后运行 API 全量 pytest，避免读取已配置的业务库；数据库测试另外使用随机 schema。pre-commit 的 API 测试也走这个完整 PG 入口，需先安装和初始化项目实例，已有实例会按需启动。数据库用例需要可用的隔离 PostgreSQL 测试库；钩子检查也不代替全部浏览器与发行产物验证。完整入口见[服务开发说明](docs/development/services.md)与[前端说明](docs/development/frontend.md)。[文档导航](docs/README.md)区分当前说明、设计参考与历史证据；归档中的路径和测试数量只描述记录时的版本。
