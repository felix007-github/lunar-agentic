# 本地组件包联调（临时）

组件源码和 npm 发布在独立的 `web-components` 仓库维护。
未发布版本的 `.tgz` 统一存放在 `frontend/.tmp/packages/`；整个 `frontend/.tmp/` 已由 Git 忽略，
旧包和临时产物可以留在本地，不用逐个删除或维护文件名白名单。

## 本地验证

在组件库中构建、测试后打包。将下面的目标路径替换为本机实际路径：

```powershell
$packDir = '你的 lunar-agentic 路径/frontend/.tmp/packages'
New-Item -ItemType Directory -Path $packDir -Force
pnpm --filter @mache-hangar/lunar-editor-core build
pnpm --filter @mache-hangar/lunar-editor-react build
pnpm --filter @mache-hangar/lunar-editor-core test
pnpm --filter @mache-hangar/lunar-editor-react test
pnpm --filter @mache-hangar/lunar-editor-core pack --pack-destination $packDir
pnpm --filter @mache-hangar/lunar-editor-react pack --pack-destination $packDir
```

在 Lunar Studio 的 `package.json` 中临时使用 `file:../../.tmp/packages/<包名>.tgz`。
工作区 `pnpm-workspace.yaml` 的 core override 临时指向 `file:.tmp/packages/<core 包名>.tgz`，
使适配器和应用共用同一份 core，避免 ProseMirror 类身份冲突。
更新本地锁文件并在仓库根目录运行验证：

```powershell
pnpm --dir frontend install
pnpm --dir frontend build:lunar-studio
pnpm --dir frontend/apps/lunar-studio test
pnpm --dir frontend test:browser:lunar-studio
```

## 验证后发布 npm

1. 在组件库按其发布流程发布已验证版本。
2. 将应用中的两个临时 `file:` 依赖改为已发布的 npm 版本，移除临时 core override。
3. 运行 `pnpm --dir frontend install` 更新锁文件，再用 `--frozen-lockfile` 验证安装及相关检查。
4. 提交 npm 版本依赖、锁文件和业务代码。

临时 `.tgz` 不提交；指向本机 `.tmp` 的依赖配置和锁文件改动也只用于联调，切回 npm 后再提交。
克隆仓库和 CI 使用已发布版本，不依赖本机临时目录。
