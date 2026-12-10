# 本地平台启动器

在仓库根目录运行 `uv run --locked scripts/setup.py` 同步锁定依赖。安装脚本分别在 `frontend/` 和 `experiments/dex/web/` 执行 `pnpm install --frozen-lockfile`。整站通过 `uv run lunar-dev` 启动，也可直接执行 `uv run --no-sync scripts/dev.py`。启动器使用 Python 标准库和已安装的依赖。只启动主站前端时，从仓库根目录运行 `pnpm --dir frontend dev`。

| profile | 进程 |
| --- | --- |
| `all`（默认） | Tools、Lunar API、Web |
| `studio` | Lunar API、Web |

例如 `uv run lunar-dev --profile studio`。`--no-web` 只启动所选后端。Lunar API 在一个进程内运行 documents、studio、search、citations 四个业务模块。Tools 是独立 MCP 服务，Lunar Gateway 由 API 进程导入。默认组合再加 Web，共三个应用子进程；PostgreSQL 是单独的数据基础设施。DEX 是独立实验。

| 参数 | 默认值 |
| --- | --- |
| `--web-port` | 5100 |
| `--api-port` | 8000 |
| `--tools-port` | 4322 |

启动器统一管理这些监听端口、公开地址与允许来源，优先于本次子进程中已有的端口设置。API 绑定 `127.0.0.1`，使用 `services/lunar-api/.venv` 和工作目录，通过 `python -B -m lunar_api --no-reload` 启动。修改后端代码后需重启开发启动器，前端保留 Vite HMR。各模块共享同一个 `/api` 入口。文件与案例使用 `/api/files`、`/api/review-cases`，文档 AI 使用 `/api/ai-editor`，搜索使用 `/api/legal`，HTML 引用标注使用 `/api/citations`。

公开配置为 `LUNAR_API_PORT`／`PORT`、`LUNAR_FRONTEND_PORT`／`FRONTEND_PORT` 和 `TOOLS_MCP_URL`。前端默认使用相对地址 `VITE_API_URL=/api`，由 Vite 转发到 API 端口。启动器同步原有 Core/AI endpoint 覆盖项以兼容现有前端配置，不输出环境变量表，也不合并或重写本地 `.env`；数据库检查复用 API 的配置解析，不回显连接信息。

正式 API 必须配置 PostgreSQL `DATABASE_URL`，缺失或连接失败会明确报错。项目本地实例由 `scripts/postgres.py install`、`init` 准备：Windows 下载校验过的运行时，macOS/Linux 自动链接本机 PostgreSQL（macOS 优先 Homebrew `postgresql@18`）。随后由 `configure` 写入 API 的本地配置。日常启动器会核对连接是否匹配项目记录，仅匹配时按需执行 PG `start`；`--check` 不启动，远程或其他 PostgreSQL 不由它启停。退出应用不会停止 PG，可用 `uv run scripts/postgres.py start`、`status`、`stop` 独立管理。

Lunar API 的默认文件根为 Git 忽略的 `data/`，API `.env` 模板中的 `DATA_DIR=../../data` 指向该位置。独立验收应先准备独立 PostgreSQL 数据库或 schema 前缀，并初始化与其匹配的文件根；之后才能指定相应绝对目录，例如：

```powershell
uv run lunar-dev --data-root C:/work/lunar-private-data --api-port 8100 --web-port 5100
```

`--data-root` 仅映射为 API 的 `DATA_DIR`，选择整个实例的内容文件根，不切换 PostgreSQL 或用户身份。默认原工作区的 Citations 表位于 `lunar_citations`，后续账号使用服务端分配的独立前缀；文件分别位于原 `data/documents/files/` 或 `data/users/<用户 ID>/documents/files/`。角色路径不能覆盖显式文件根。每位用户的数据库会校验绑定的 Documents 文件根，不能随意换成另一目录或把 `--data-root` 当作整个数据库的隔离选项。API 自身的相对 `DATA_DIR`／`--data-dir` 以 API 项目目录解析；安装包找不到源码仓库时，默认文件根为工作目录下的 `data/`。

未显式指定总根时，API 统一使用默认 `data/` 或显式配置的文件根，不再发现旧业务服务目录。已完成迁移的旧源快照、校验报告与退役工具代码保留在 `data/backups/`；当前源码不再提供 SQLite 导入或旧目录归并命令。启动器本身不复制、备份或删除数据，模型与其他业务配置由 Lunar API 读取。

`--check` 仅检查解释器、依赖和空闲端口，不启动数据库；`--smoke` 启动并等待就绪后退出。后端并行启动，通过 readiness 后才启动 Web，避免浏览器在 API 监听前发起代理请求；两个阶段共用一次启动超时预算，已有后端在等待 Web 时仍受监控。API 检查 `/health`，Web 检查 Vite 专用的 `/__lunar_dev_health`，均验证 JSON 状态和服务标识；Web 探测不请求首页，不等待 HTML/CSS 转换或完整应用编译。readiness 不调用模型；Tools 仅检查 TCP 监听，不声称验证了 MCP 协议。数据库配置完成后，即使保留 `STUDIO_AI_PROVIDER=none` 且未配置模型端点，仍可读取历史；启用 `gateway` 后必须满足 Studio 的模型配置校验。

Vite 仅以 `frontend/index.html` 扫描应用依赖，文件监听排除 `.cache/` 和 `coverage/`；Git 忽略不会自动排除开发服务器的扫描、监听。缓存内的测试 HTML、构建产物和报告保留在原处，不参与主站预热，也不因启动失败被删除。

端口重复或占用时启动前失败，不接管或终止已有服务。子进程启动／运行失败时清理本次启动的其他进程。Ctrl+C 先请求退出，默认每进程最多等待 5 秒，再清理自有进程树。Windows 通过隐藏窗口、独立进程组和 Job Object 管理子孙进程；无法发送控制台信号时按有界超时关闭自有 Job。`--startup-timeout`、`--shutdown-timeout` 可调整等待秒数。业务恢复仍须显式操作，退出不表示远端模型未计费。

验证启动器：

```powershell
python -m unittest discover -s scripts/tests -v
```

完整 API 和 PG 回归使用 `uv run scripts/postgres.py test`，它选择独立的 `lunar_agentic_test` 并清空测试子进程的业务 `DATABASE_URL`。pre-commit 的 API 测试也调用此入口；数据库测试均使用 PostgreSQL；单独执行测试子集不替代完整提交检查。

## 登录与用户文件维护

未登录访问业务页面会进入 `/login`。启动器默认为 API 子进程启用本地管理员初始化：尚无任何账号时创建 `admin` / `Abc123` 并认领现有工作区；已有任何账号时完全保留现状，不重置密码或启用状态。用户仍可自行注册，后续账号从独立工作区开始。

`--no-local-admin` 关闭本次初始化，`--local-admin` 显式启用；未传参数时，启动器尊重进程环境中的 `AUTH_LOCAL_ADMIN`，未设置则启用。API 本身的该开关默认关闭，直接启动 API 不自动创建账号。关闭初始化不会删除已经创建的管理员。接口、事务和密码规则见 [Auth 本地默认管理员](../services/lunar-api/src/lunar_api/auth/README.md#本地默认管理员)。

启动器的 `/health` 就绪检查不需要登录，也不会代替业务认证。实际历史、编辑、搜索、引用标注、下载与 API 文档均要求登录，管理员账号管理不授予跨用户数据读取权限。

用户会话和业务数据在同一个 API 进程中按身份分派；PostgreSQL schema、内容文件和可选 Qdrant collection 分别隔离。默认会话固定有效期为 `AUTH_SESSION_HOURS=12`，本机 HTTP 使用 `AUTH_COOKIE_SECURE=false`，HTTPS 场景应为 `true`。工作区初始化后再次校验会话，管理员操作与改密在事务内复验身份和权限。重启应用不会清空 PostgreSQL 中的账号与未过期会话；进程内任务和锁仍按单 API 实例管理。公开认证端点、撤销规则及连接池预算见 [Auth 说明](../services/lunar-api/src/lunar_api/auth/README.md)。

启动器及当前 HTTP 策略面向本机开发；远程或 HTTPS 部署还需相应的 Host、Origin 与代理配置，不能只改 Cookie 开关。前端默认同源 `/api` 代理已包含会话请求所需的地址关系。

回收文件使用 `uv run --directory services/lunar-api python -m lunar_api.documents.cleanup_files`，默认只预览原工作区；为其他用户维护时，加 `--user-id` 与账号列表中的实际 UUID。该命令只使用已登记的用户存储，未知账号或未初始化的元数据会拒绝执行；确认预览后才加 `--apply`。不能仅改 `--data-dir` 用一位用户的元数据清理另一人的目录，备份不在回收范围内。

## 清理依赖与缓存

`scripts/clean.py` 只删除可重建的依赖、缓存和构建产物。默认是 dry run，传 `--apply` 才执行；`data/`、`.git/`、`outputs/` 和 `.env` 永远不会被触碰。

```powershell
uv run lunar-clean                         # 预览 caches + build
uv run lunar-clean --apply                 # 删除 caches + build
uv run lunar-clean --deps --apply          # 加 node_modules 和 .venv
uv run lunar-clean --all --apply           # deps + caches + build
uv run lunar-clean --global --apply --yes  # 另清 pnpm store、uv cache 和浏览器下载
```

删除依赖前先停止平台；脚本检测到 8000/5100/4322 有监听时会拒绝 `--deps`，`--force` 可跳过。等价的直接入口是 `uv run --no-sync scripts/clean.py`。

## 本地 Qdrant（无 Docker）

检索只需要 Qdrant；embedding 由本机 Ollama 提供（`127.0.0.1:11434`，`bge-m3`）。Qdrant 使用官方 macOS arm64 二进制，放在 Git 忽略的 `.tools/qdrant/`，数据继续使用 `data/qdrant-storage/`。

首次安装：

```bash
mkdir -p .tools/qdrant
curl -L -o /tmp/qdrant.tar.gz \
  https://github.com/qdrant/qdrant/releases/download/v1.20.3/qdrant-aarch64-apple-darwin.tar.gz
tar -xzf /tmp/qdrant.tar.gz -C .tools/qdrant
```

启动：

```bash
scripts/qdrant-local.sh
```

默认监听 `127.0.0.1:16333`（gRPC `16334`），可用 `QDRANT_HTTP_PORT` / `QDRANT_GRPC_PORT` 覆盖。`services/lunar-api/.env` 已经指向这个地址；启动后可以验证：

```bash
curl http://127.0.0.1:16333/collections
curl http://127.0.0.1:16333/collections/lunar_orchestrator_chunks
```

`.tools/` 已被 `.gitignore` 忽略；`lunar-clean` 不会删除 `.tools/` 或 `data/`。
