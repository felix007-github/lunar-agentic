# DEX Lab

独立的 React + TypeScript 钱包工作台，在本目录管理 pnpm 配置和锁文件。后端位于 `experiments/dex/api`，使用 Python + FastAPI。

## 当前版本：钱包基础

- 浏览器注入钱包连接与断开（例如 MetaMask / Rabby）。
- Base 主网（chainId 8453）识别与切换。
- 读取已连接账户在 Base 的 ETH 余额，30 秒刷新，也可手动刷新。
- 展示地址、连接失败、错误网络、RPC 失败与后端可用状态。
- FastAPI 健康检查和配置接口，开发时由 Vite 同源代理。

本阶段只读取数据和切换网络，不发起授权或兑换，不需要充值。余额由浏览器通过公共 RPC 查询，Python 后端暂不参与钱包操作。

## 安装与启动

环境要求和统一安装见[仓库说明](../../../README.md)。首次在仓库根目录运行：

```powershell
uv run --locked scripts/setup.py
```

只同步 DEX 前端依赖时，在本目录运行 `pnpm install --frozen-lockfile`。然后在仓库根目录用两个终端分别启动：

```powershell
uv run --directory experiments/dex/api dev
pnpm --dir experiments/dex/web dev
```

前端地址为 [127.0.0.1:5173](http://127.0.0.1:5173)，
API 文档为 [127.0.0.1:8002/docs](http://127.0.0.1:8002/docs)。
Vite 将 `/api` 代理到 DEX API。后端 `dev` 命令启用重载，`start` 命令关闭重载。

如需更换公共 RPC，将本应用的 `.env.example` 复制为 `.env.local` 后修改。
`VITE_` 变量会暴露在浏览器，不能保存秘密；默认公共 RPC 可能限流。

## 验证

在仓库根目录执行：

```powershell
pnpm --dir experiments/dex/web build
uv run --directory experiments/dex/api pytest
```

手动验收：

1. 未安装钱包时提示安装；有钱包时能连接、拒绝后重试及断开。
2. 切换钱包账户，展示的地址和余额属于新账户。
3. 切到其他网络，隐藏余额并提示切换 Base；拒绝切换后可以重试。
4. RPC 失败时展示错误，不将错误显示为零余额。
5. 停止 Python 后端，页面显示服务未连接；重启后点击重试可恢复。

## 目录与下一步

`experiments/dex/web/src/config.ts`：链与钱包配置。
`experiments/dex/web/src/App.tsx`：钱包工作台和后端状态。
`experiments/dex/api/src/dex_api/app.py`：后端接口。

下一步按顺序完成：白名单 ERC-20 余额与金额精度 → AMM 教学计算器 → Python 代理 0x 报价 → 授权与 Swap → 交易恢复 → 基础行情。真实报价需要自行配置 0x API 密钥；当前不使用模拟报价冒充真实行情。

依赖版本以本目录的 `pnpm-lock.yaml` 和 `experiments/dex/api/uv.lock` 为准。当前使用 wagmi 3.x，阅读教程时对应其 3.x 文档（`useConnection`、`useConnectors` 和 mutation API）。只使用浏览器注入钱包，不安装额外钱包 SDK。

前端运行在 5173，Vite 将 `/api` 代理到 DEX API 的 8002 端口，可与审核应用并行运行。
后端布局采用 `src/dex_api`、`tests`、独立 `pyproject.toml` 和 `uv.lock`，详见 [DEX API](../api/README.md)。
提交钩子按变更范围运行 DEX 前端类型检查和后端接口测试。
