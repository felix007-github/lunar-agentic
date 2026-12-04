# 本地平台启动器

安装锁定依赖后，从仓库根目录运行 `uv run lunar-dev`。它是平台启动器的正式入口，最终执行 `scripts/dev.py`；`uv run --no-sync scripts/dev.py` 和 `pnpm dev:platform` 是等价入口，后者保留给前端优先的工作流。启动器只使用 Python 标准库，不安装依赖、不修改锁文件、不重装 editor 包。原 `pnpm dev` 仍只启动前端。

| profile | 进程 |
| --- | --- |
| `all`（默认） | Tools、Lunar API、Web |
| `studio` | Lunar API、Web |

例如 `uv run lunar-dev --profile studio`。`--no-web` 只启动所选后端。Lunar API 在一个进程内运行 documents、studio、search、citations 四个业务模块。Tools 是独立 MCP 服务，Lunar Gateway 由 API 进程导入。默认组合再加 Web，共三个进程。DEX 是独立实验。

| 参数 | 默认值 |
| --- | --- |
| `--web-port` | 5100 |
| `--api-port` | 8000 |
| `--tools-port` | 4322 |

启动器统一管理这些监听端口、公开地址与允许来源，优先于本次子进程中已有的端口设置。API 绑定 `127.0.0.1`，使用 `services/lunar-api/.venv` 和工作目录，通过 `python -B -m lunar_api --no-reload` 启动。修改后端代码后需重启开发启动器，前端保留 Vite HMR。各模块共享同一个 `/api` 入口。文件与案例使用 `/api/files`、`/api/review-cases`，文档 AI 使用 `/api/ai-editor`，搜索使用 `/api/legal`，HTML 引用标注使用 `/api/citations`。

公开配置为 `LUNAR_API_PORT`／`PORT`、`LUNAR_FRONTEND_PORT`／`FRONTEND_PORT` 和 `TOOLS_MCP_URL`。前端默认使用相对地址 `VITE_API_URL=/api`，由 Vite 转发到 API 端口。启动器同步原有 Core/AI endpoint 覆盖项以兼容现有前端配置，不输出环境变量表，也不读取、合并或重写本地 `.env`。

Lunar API 源码 checkout 默认使用仓库根 Git 忽略的 `data/`；API `.env` 模板中的 `DATA_DIR=../../data` 指向该位置。需要独立验收时给出绝对目录：

```powershell
uv run lunar-dev --data-root C:/work/lunar-private-data --api-port 8100 --web-port 5100
```

`--data-root` 映射为 API 的 `DATA_DIR`，强制使用所选根的 documents、studio、search 三个数据子目录，Citations 的数据库位于 search 子目录。角色路径和旧配置不能覆盖该隔离根。API 自身的相对 `DATA_DIR`／`--data-dir` 以 API 项目目录解析；安装包找不到源码仓库时，默认数据根为工作目录下的 `data/`。

未显式指定总根时，统一根三目录齐全后优先读取，旧路径发现只作迁移前兜底。集中旧数据需要按 [API 迁移说明](../services/lunar-api/README.md#集中已有数据) 显式执行；迁移器保留源文件，验证压缩备份后再独立清理旧布局。本机数据集中与旧布局清理已完成，原始数据和配置的已验证备份位于 `data/backups/`，日常配置已固定到统一根。启动器本身不复制、备份或删除数据。模型与其他业务配置由 Lunar API 读取。

`--check` 仅检查解释器、依赖和空闲端口；`--smoke` 启动并等待就绪后退出。后端并行启动，通过 readiness 后才启动 Web，避免浏览器在 API 监听前发起代理请求；两个阶段共用一次启动超时预算，已有后端在等待 Web 时仍受监控。readiness 不调用模型；Tools 仅检查 TCP 监听，不声称验证了 MCP 协议。保留模板默认的 `STUDIO_AI_PROVIDER=none` 且未配置模型端点时，仍可启动并读取历史；启用 `gateway` 后必须满足 Studio 的模型配置校验。

端口重复或占用时启动前失败，不接管或终止已有服务。子进程启动／运行失败时清理本次启动的其他进程。Ctrl+C 先请求退出，默认每进程最多等待 5 秒，再清理自有进程树。Windows 通过隐藏窗口、独立进程组和 Job Object 管理子孙进程；无法发送控制台信号时按有界超时关闭自有 Job。`--startup-timeout`、`--shutdown-timeout` 可调整等待秒数。业务恢复仍须显式操作，退出不表示远端模型未计费。

验证启动器：

```powershell
python -m unittest discover -s scripts/tests -v
```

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
