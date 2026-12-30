# 仓库脚本

在仓库根目录运行 `uv run --locked scripts/setup.py` 同步锁定依赖。安装脚本分别在 `frontend/` 和 `experiments/dex/web/` 执行 `pnpm install --frozen-lockfile`。整站通过 `uv run lunar-dev` 启动，也可直接执行 `uv run --no-sync scripts/dev.py`。启动器使用 Python 标准库和已安装的依赖。只启动主站前端时，从仓库根目录运行 `pnpm --dir frontend dev`。

| profile | 进程 |
| --- | --- |
| `all`（默认） | Lunar AI、Lunar API、Web |
| `studio` | Lunar AI、Lunar API、Web |

例如 `uv run lunar-dev --profile studio`。`--no-web` 只启动所选后端。Lunar API 在一个进程内运行 documents、studio、search、citations 四个业务模块。Lunar AI 通过内部 RPC 接收授权快照，独立执行模型、Agent 与检索计算。默认组合再加 Web，共三个应用子进程。PostgreSQL 单独运行，DEX 是独立实验。

| 参数 | 默认值 |
| --- | --- |
| `--web-port` | 5100 |
| `--api-port` | 8000 |
| `--ai-port` | 8100 |

启动器统一管理这些监听端口、公开地址与允许来源，优先于本次子进程中已有的端口设置。API 绑定 `127.0.0.1`，使用 `services/lunar-api/.venv` 和工作目录，通过 `python -B -m lunar_api --no-reload` 启动。修改后端代码后需重启开发启动器，前端保留 Vite HMR。各模块共享同一个 `/api` 入口。文件与 HTML 资料使用 `/api/files`、`/api/html-documents`，文档 AI 使用 `/api/ai-editor`，Assistant 使用 `/api/legal`，HTML 附件使用 `/api/citations`。

公开配置为 `LUNAR_API_PORT`／`PORT`、`LUNAR_FRONTEND_PORT`／`FRONTEND_PORT`、`LUNAR_AI_URL`。前端默认使用相对地址 `VITE_API_URL=/api`，由 Vite 转发到 API 端口。启动器同步原有 Core/AI endpoint 覆盖项以兼容现有前端配置，不输出环境变量表，也不合并或重写本地 `.env`；数据库检查复用 API 的配置解析，不回显连接信息。

正式 API 必须配置 PostgreSQL `DATABASE_URL`，缺失或连接失败会明确报错。项目本地实例由 `scripts/postgres.py install`、`init` 准备：Windows 下载校验过的运行时，macOS/Linux 自动链接本机 PostgreSQL（macOS 优先 Homebrew `postgresql@18`）。随后由 `configure` 写入 API 的本地配置。日常启动器会核对连接是否匹配项目记录，仅匹配时按需执行 PG `start`；`--check` 不启动，远程或其他 PostgreSQL 不由它启停。退出应用不会停止 PG，可用 `uv run scripts/postgres.py start`、`status`、`stop` 独立管理。

Lunar API 的默认文件根为 Git 忽略的 `data/`，API `.env` 模板中的 `DATA_DIR=../../data` 指向该位置。独立验收应先准备独立 PostgreSQL 数据库或 schema 前缀，并初始化与其匹配的文件根；之后才能指定相应绝对目录，例如：

```powershell
uv run lunar-dev --data-root C:/work/lunar-private-data --api-port 8000 --ai-port 8200 --web-port 5100
```

`--data-root` 仅映射为 API 的 `DATA_DIR`，选择整个实例的内容文件根，不切换 PostgreSQL 或用户身份。默认原工作区的 Citations 表位于 `lunar_citations`，后续账号使用服务端分配的独立前缀；文件分别位于原 `data/documents/files/` 或 `data/users/<用户 ID>/documents/files/`。角色路径不能覆盖显式文件根。每位用户的数据库会校验绑定的 Documents 文件根，不能随意换成另一目录或把 `--data-root` 当作整个数据库的隔离选项。API 自身的相对 `DATA_DIR`／`--data-dir` 以 API 项目目录解析；安装包找不到源码仓库时，默认文件根为工作目录下的 `data/`。

未显式指定总根时，API 统一使用默认 `data/` 或显式配置的文件根，不再发现旧业务服务目录。已完成迁移的旧源快照、校验报告与退役工具代码保留在 `data/backups/`；当前源码不再提供 SQLite 导入或旧目录归并命令。启动器本身不复制、备份或删除数据，模型配置由 Lunar AI 读取，兼容现有 API `.env` 中的模型设置；业务配置仍由 API 读取。

`--check` 仅检查解释器、依赖和空闲端口，不启动数据库。`--smoke` 启动并等待就绪后退出。后端并行启动，通过 readiness 后才启动 Web，避免浏览器在 API 监听前发起代理请求。两个阶段共用一次启动超时预算，已有后端在等待 Web 时仍受监控。API 和 AI 检查 `/health`，Web 检查 Vite 专用的 `/__lunar_dev_health`，均验证 JSON 状态和服务标识。Web 探测不请求首页。readiness 只验证服务启动状态。数据库配置完成后，即使保留 `STUDIO_AI_PROVIDER=none` 且未配置模型端点，仍可读取历史。启用 `gateway` 后必须满足 Studio 的模型配置校验。

Vite 仅以 `frontend/index.html` 扫描应用依赖，文件监听排除 `.cache/` 和 `coverage/`；Git 忽略不会自动排除开发服务器的扫描、监听。缓存内的测试 HTML、构建产物和报告保留在原处，不参与主站预热，也不因启动失败被删除。

端口重复或占用时启动前失败，不接管或终止已有服务。子进程启动／运行失败时清理本次启动的其他进程。Ctrl+C 先请求退出，默认每进程最多等待 5 秒，再清理自有进程树。Windows 通过隐藏窗口、独立进程组和 Job Object 管理子孙进程；无法发送控制台信号时按有界超时关闭自有 Job。`--startup-timeout`、`--shutdown-timeout` 可调整等待秒数。退出后仍可读取已保存的会话和结果。

验证启动器：

```powershell
python -m unittest discover -s scripts/tests -v
```

完整 API 和 PG 回归使用 `uv run scripts/postgres.py test`，它选择独立的 `lunar_agentic_test` 并清空测试子进程的业务 `DATABASE_URL`。pre-commit 的 API 测试也调用此入口；数据库测试均使用 PostgreSQL；单独执行测试子集不替代完整提交检查。

## 登录与用户文件维护

未登录访问业务页面会进入 `/login`。启动器默认为 API 子进程启用本地管理员初始化：尚无任何账号时创建 `admin` / `Abc123` 并认领现有工作区；已有任何账号时完全保留现状，不重置密码或启用状态。用户仍可自行注册，后续账号从独立工作区开始。

`--no-local-admin` 关闭本次初始化，`--local-admin` 显式启用；未传参数时，启动器尊重进程环境中的 `AUTH_LOCAL_ADMIN`，未设置则启用。API 本身的该开关默认关闭，直接启动 API 不自动创建账号。关闭初始化不会删除已经创建的管理员。接口、事务和密码规则见 [Auth 本地默认管理员](../services/lunar-api/docs/auth.md#本地默认管理员)。

启动器的 `/health` 就绪检查为公开入口。访问历史、编辑、问答、附件和 API 文档均要求登录。管理员账号管理权限仅适用于账号操作。

用户会话和业务数据在同一个 API 进程中按身份分派；PostgreSQL schema、内容文件和可选 Qdrant collection 分别隔离。`AUTH_SESSION_HOURS` 默认 `24` 小时，活动续期会重置会话闲置期限。本机 HTTP 使用 `AUTH_COOKIE_SECURE=false`，HTTPS 场景应为 `true`。工作区初始化后再次校验会话，管理员操作与改密在事务内复验身份和权限。重启应用不会清空 PostgreSQL 中的账号与未过期会话；进程内任务和锁仍按单 API 实例管理。公开认证端点、撤销规则及连接池预算见 [Auth 说明](../services/lunar-api/docs/auth.md)。

启动器及当前 HTTP 策略面向本机开发；远程或 HTTPS 部署还需相应的 Host、Origin 与代理配置，不能只改 Cookie 开关。前端默认同源 `/api` 代理已包含会话请求所需的地址关系。

从仓库根目录运行 `uv run --locked scripts/document_cleanup.py` 回收文档文件。命令复用已安装的 API 依赖；根环境未安装 API 包时自动切换至 `services/lunar-api/.venv`，无需手动设置 `PYTHONPATH`。默认只预览原工作区中超过 24 小时且无引用的文件，`--older-than-hours` 可调整过期时长，添加 `--apply` 才会实际删除。

为其他用户维护时，加 `--user-id` 与账号列表中的实际 UUID。该命令只使用已登记的用户存储，未知账号或未初始化的元数据会拒绝执行。`--data-dir` 必须与选中用户的配置目录一致，不能用一位用户的元数据清理另一人的目录；备份不在回收范围内。完整行为见 [Documents 文件维护](../services/lunar-api/docs/documents.md#验证)。

## 公共契约同步

从仓库根目录运行 `uv run --locked scripts/sync_public_contracts.py`，将编辑器公共 Schema 同步到 AI 包；加 `--check` 只检查副本是否一致。脚本只用 Python 标准库，无需 AI 环境，通过自身位置定位契约目录，使用脚本绝对路径也可从其他工作目录运行。契约维护规则见[公共编辑契约](../contracts/lunar-ai-edit-v1/README.md#同步测试与发布)。

文档回收与契约同步等维护入口集中在本目录；各服务的生产启动入口和 API 初始化时执行的数据库迁移仍保留在服务内。

## Data Bank 问答评测

Data Bank 检索回归使用 `uv run --locked scripts/evaluate_rag.py`。离线默认验证混合检索，pre-commit 使用同一入口。使用 `--retrieval-mode lexical`、`--retrieval-mode hybrid` 或 `--retrieval-mode pageindex` 单独验收，评测发生回退时返回非零退出码。真实 Embedding 与模型测评需显式选择 live 模式。指标与运行边界见 [Data Bank RAG](../docs/DATA_BANK_RAG.md) 和[评测说明](../evals/data-bank/README.md)。

手动复测本地脱敏业务集时，使用 `uv run --locked scripts/evaluate_rag.py --suite business --mode live`。只校验本地资料清单时，使用 `uv run --locked scripts/evaluate_rag.py --suite business --validate-only`。[业务复测说明](../evals/data-bank/README.md#8-题业务复测)

## 清理依赖与缓存

`scripts/clean.py` 只删除可重建的依赖、缓存和构建产物。默认是 dry run，传 `--apply` 才执行；`data/`、`.git/`、`outputs/` 和 `.env` 永远不会被触碰。

```powershell
uv run lunar-clean                         # 预览 caches + build
uv run lunar-clean --apply                 # 删除 caches + build
uv run lunar-clean --caches --apply        # 只删除缓存
uv run lunar-clean --build --apply         # 只删除构建产物
uv run lunar-clean --deps --apply          # 只删除 node_modules 和 .venv
uv run lunar-clean --all --apply           # deps + caches + build
uv run lunar-clean --global --apply --yes  # 另清 pnpm store、uv cache 和浏览器下载
```

删除依赖前先停止平台。脚本检测到 8000/8100/5100 有监听时会拒绝 `--deps`，可用 `--force` 覆盖。部分删除失败时会继续处理其他目标，最终返回非零退出码。等价的直接入口是 `uv run --no-sync scripts/clean.py`。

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

默认监听 `127.0.0.1:16333`（gRPC `16334`），可用 `QDRANT_HTTP_PORT` / `QDRANT_GRPC_PORT` 覆盖。应用通过 Lunar AI 的 `STUDIO_QDRANT_URL` 连接，示例配置见 [`services/lunar-ai/.env.example`](../services/lunar-ai/.env.example)。启动后可以验证：

```bash
curl http://127.0.0.1:16333/collections
curl http://127.0.0.1:16333/collections/lunar_orchestrator_chunks
```

`.tools/` 已被 `.gitignore` 忽略；`lunar-clean` 不会删除 `.tools/` 或 `data/`。
