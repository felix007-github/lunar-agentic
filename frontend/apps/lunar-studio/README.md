# Lunar Studio

HTML 文档审阅与 AI 编辑应用，使用 React、TypeScript 和 Vite。
对接 Core 的文件/案例存储，以及 Orchestrator 的模型、提案、校验和检索接口。

## 当前页面

| 路由 | 用途 |
| --- | --- |
| `/files-center` | 文件上传、审核案例列表、分页、打开与删除 |
| `/human-loop/:id` | 文档审阅、HTML 编辑、AI 助手和 Skill 校验 |

根路径进入 `/files-center`。旧 `/preview` 页面及独立的 PDF 预览组件已移除。
编辑器内部仍可能保留页码元数据/扩展契约，不代表当前页面提供 PDF 预览。

## 安装与启动

首次从仓库根目录运行 `uv run --locked scripts/setup.py`。
以下命令分别放在独立终端中执行：

```powershell
uv run --directory services/core-service core
uv run --directory services/orchestrator orchestrator
pnpm --dir frontend dev:lunar-studio
```

应用地址：[localhost:5000](http://localhost:5000)。后端端口分别为 8000 和 8001。

## 配置与依赖

文档 AI 使用前端环境变量 `VITE_AI_EDITOR_ENDPOINT` 与 `VITE_AI_RETRIEVAL_ENDPOINT`。
开发时分别指向 Orchestrator 的 `/api/ai-editor/chat` 与 `/api/ai-editor/retrieval`。
校验默认从聊天端点推导，也可由 `VITE_AI_VALIDATION_ENDPOINT` 覆盖。
请参考现有本地开发配置和[服务说明](../../../services/orchestrator/README.md)。

Core API 基址目前由 `src/utils/common.ts` 按 Vite mode 选择，部署时须检查该配置，
不能只修改 AI 环境变量。模型凭证放后端 `.env`，不放 `VITE_` 变量。

通用 UI、编辑内核和 React 适配器通过 `@mache-hangar` npm 包引入。
产品修订规则、引文、AI 协议和页面协调代码位于本应用 `src/editor`。

## 构建与验证

以下命令从仓库根目录执行：

```powershell
pnpm --dir frontend build:lunar-studio
pnpm --dir frontend --filter lunar-studio lint
pnpm --dir frontend --filter lunar-studio test:unit
pnpm --dir frontend --filter lunar-studio test:editor
pnpm --dir frontend test:browser:lunar-studio
```

`test:editor` 验证编辑器与产品集成。`test:browser:lunar-studio` 顺序运行三组隔离浏览器回归：

- `test:e2e:ai`：当前 `/human-loop/:id` 页面，接受/拒绝、过期保护、保存、源码导出、撤销重做及全文替换。
- `test:e2e:sse`：真实 Python Orchestrator HTTP/CORS/SSE 与聊天历史，覆盖取消、断流、同步重试、刷新及文档隔离。
- `test:e2e:navigation`：已接受修改的节点定位、重载后的引用、展开/滚动/高亮及删除后的失效处理。

首次执行先运行统一安装，以准备 Orchestrator 的 Python 环境和 Puppeteer 浏览器。
测试使用内存 Core 存储与可控模型替身，不读取运行数据库或真实模型凭证；测试进程在结束时清理。
当前收尾范围与验证结果见[迁移验收状态](../../../docs/MIGRATION_STATUS.md)，旧测试数量保留在历史归档。

## 进一步阅读

- [Human Loop 页面](src/pages/human-loop/README.md)
- [编辑器装配](src/editor/README.md)
- [Assistant 模块](src/components/Assistant/README.md)
- [Assistant 集成细节](../../../docs/lunar-studio/ASSISTANT_INTEGRATION.md)
- [编辑器数据流](../../LUNAR_EDITOR_DATA_FLOW.md)
- [Core Service](../../../services/core-service/README.md)
