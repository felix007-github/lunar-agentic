# DEX Lab

独立的 React + TypeScript 钱包工作台，接入当前 pnpm workspace；后端位于 `services/dex-api`，使用 Python + FastAPI。

## 当前版本：钱包基础

- 浏览器注入钱包连接与断开（例如 MetaMask / Rabby）。
- Base 主网（chainId 8453）识别与切换。
- 读取已连接账户在 Base 的 ETH 余额，30 秒刷新，也可手动刷新。
- 展示地址、连接失败、错误网络、RPC 失败与后端可用状态。
- FastAPI 健康检查和配置接口，开发时由 Vite 同源代理。

本阶段只读取数据和切换网络，不发起授权或兑换，不需要充值。余额由浏览器通过公共 RPC 查询，Python 后端暂不参与钱包操作。

## 启动（Windows PowerShell）

环境：Node.js 22.12+（或符合 Vite 要求的更新版本）、Python 3.12+、uv。

首次开发在仓库根目录运行 `uv run --locked scripts/setup.py`，统一安装前后端依赖及 Git 钩子。

终端一，从仓库根目录启动后端：

```powershell
cd services/dex-api
uv sync --locked
uv run dev
```

`uv run dev` 启用自动重载；`uv run start` 关闭自动重载。两个命令均监听 `127.0.0.1:8002`，在 `services/dex-api/pyproject.toml` 的 `[project.scripts]` 中映射至 `src/dex_api/cli.py` 的函数。

终端二，启动前端：

```powershell
cd frontend
pnpm install --frozen-lockfile
pnpm dev:dex-lab
```

在安装了浏览器钱包的浏览器中打开 http://127.0.0.1:5173 。API 文档：http://127.0.0.1:8002/docs 。

可选：将 本应用目录的 `.env.example` 复制为 `.env.local`，修改公共 RPC 地址。`VITE_` 变量会暴露在浏览器，不能放需要保密的 API 密钥。默认公共 RPC 可能限流。

## 验证

```powershell
pnpm --dir frontend build:dex-lab
uv run --directory services/dex-api pytest
```

手动验收：

1. 未安装钱包时提示安装；有钱包时能连接、拒绝后重试及断开。
2. 切换钱包账户，展示的地址和余额属于新账户。
3. 切到其他网络，隐藏余额并提示切换 Base；拒绝切换后可以重试。
4. RPC 失败时展示错误，不将错误显示为零余额。
5. 停止 Python 后端，页面显示服务未连接；重启后点击重试可恢复。

## 目录与下一步

`frontend/apps/dex-lab/src/config.ts`：链与钱包配置。
`frontend/apps/dex-lab/src/App.tsx`：钱包工作台和后端状态。
`services/dex-api/src/dex_api/app.py`：后端接口。

下一步按顺序完成：白名单 ERC-20 余额与金额精度 → AMM 教学计算器 → Python 代理 0x 报价 → 授权与 Swap → 交易恢复 → 基础行情。真实报价需要自行配置 0x API 密钥；当前不使用模拟报价冒充真实行情。

依赖版本以 工作区 `frontend/pnpm-lock.yaml` 和 `services/dex-api/uv.lock` 为准。当前使用 wagmi 3.x，阅读教程时对应其 3.x 文档（`useConnection`、`useConnectors` 和 mutation API）。只使用浏览器注入钱包，不安装额外钱包 SDK。

前端运行在 5173，Vite 将 `/api` 代理到 DEX API 的 8002 端口，可与审核应用并行运行。
后端布局采用 `src/dex_api`、`tests`、独立 `pyproject.toml` 和 `uv.lock`，详见 [DEX API](../../../services/dex-api/README.md)。
提交钩子按变更范围运行 DEX 前端类型检查和后端接口测试。
