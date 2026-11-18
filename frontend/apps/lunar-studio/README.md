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

通用 UI、编辑内核和 React 适配器通过 `@mache-hangar` 包引入。
表格增强版编辑器可使用[临时本地包](../../../docs/lunar-studio/LOCAL_PACKAGES.md)联调，
产物存放于 Git 忽略的 `frontend/.tmp/packages/`，验证后发布 npm 并切回发布版本。
产品修订规则、引文、AI 协议和页面协调代码位于本应用 `src/editor`。

表格 UI 从组件库的 `extensions/table-ui` 与 `extensions/table-ui.css` 引入，应用只传入状态、命令回调和容器引用。
富文本工具栏支持按尺寸插入表格；光标进入表格后，在表格旁显示浮动图标工具栏、整表边框和当前单元格高亮。
列、行、单元格菜单提供增删、表头和合并拆分；独立属性面板提供对齐、背景、表格宽度和删除，标题可直接切换。
工具栏随编辑区与表格横纵滚动定位，表格离开视口或点击编辑区外时隐藏。Alt + F10 聚焦工具栏，方向键切换按钮，Esc 返回文档。
跨单元格拖选（含空格）或 Shift + 单击选中矩形区域，合并菜单显示选中数量与禁用原因。Tab 切换单元格，
末格 Tab 增加一行。原列宽拖拽继续可用，修改进入同一套源码、保存与撤销重做链路。
跨格拖动会接管鼠标并限制在当前表格内，不再扩展到下方正文；格内文字选择、双击选词和三击选段保留。
不规则表格保留原始内容并禁用结构操作，可在 Raw Editor 中调整 HTML。

开发服务按实际安装的编辑器包隔离 Vite 缓存，并在本地包安装完成后自动重新加载。
浏览器回归使用各自独立的缓存目录，避免覆盖正在运行的开发服务缓存。

## 构建与验证

以下命令从仓库根目录执行：

```powershell
pnpm --dir frontend build:lunar-studio
pnpm --dir frontend --filter lunar-studio lint
pnpm --dir frontend --filter lunar-studio test:unit
pnpm --dir frontend --filter lunar-studio test:editor
pnpm --dir frontend --filter lunar-studio test:e2e:tables
pnpm --dir frontend test:browser:lunar-studio
```

`test:editor` 验证编辑器与产品集成。`test:browser:lunar-studio` 顺序运行四组隔离浏览器回归：

- `test:e2e:tables`：浮动图标工具栏、tooltip、键盘聚焦、横纵滚动/缩放避让、表格编辑与保存重载；无需 Python 服务。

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
