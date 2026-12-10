# DEX 实验

保留原 DEX Lab 的钱包连接和 Base 网络实验，独立于主平台。

- [web](web/README.md)：钱包连接、网络和余额页面。
- [api](api/README.md)：健康检查与公开网络配置。

在仓库根目录分别启动：

```powershell
uv run --directory experiments/dex/api dev
pnpm --dir experiments/dex/web dev
```

前端在 `experiments/dex/web/` 管理 pnpm 配置和锁文件，后端在 `experiments/dex/api/` 管理 uv 环境。
