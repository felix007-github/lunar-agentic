# DEX 实验

保留原 DEX Lab 的钱包连接和 Base 网络实验，独立于 Studio 与 Loop。

- [web](web/README.md)：钱包连接、网络和余额页面。
- [api](api/README.md)：健康检查与公开网络配置。

在仓库根目录分别启动：

```powershell
uv run --directory experiments/dex/api dev
pnpm dev:dex-lab
```

沿用根 pnpm 工作区和自身 uv 环境，不新增平台依赖。
