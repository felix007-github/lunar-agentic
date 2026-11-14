# DEX API

DEX Lab 的独立 FastAPI 后端，目前提供健康检查和 Base 网络配置。
钱包连接、余额读取和签名留在浏览器，不保管私钥，也不发起授权或交易。

## 安装与启动

首次开发在仓库根目录运行 `uv run --locked scripts/setup.py`，统一安装全部依赖与 Git 钩子。
只安装本服务时，在本目录执行 `uv sync --locked`。

```powershell
uv run dev
```

开发服务监听 `http://127.0.0.1:8002`，API 文档为 `/docs`。
`uv run start` 关闭自动重载；`uv run python -m dex_api` 等同开发启动。
前端开发服务在 5173 端口，将 `/api` 请求代理到本服务。

## 目录与验证

```text
services/dex-api/
|-- src/dex_api/
|   |-- __init__.py
|   |-- __main__.py       模块启动入口
|   |-- app.py            FastAPI 应用和接口
|   `-- cli.py            dev / start 命令
|-- tests/               接口契约测试
|-- pyproject.toml
`-- uv.lock
```

在本目录运行 `uv run pytest` 验证接口契约。
`GET /api/health` 返回服务状态，`GET /api/config` 返回 Base 链配置和交易禁用状态。
前端运行说明见 [DEX Lab](../../frontend/apps/dex-lab/README.md)。
