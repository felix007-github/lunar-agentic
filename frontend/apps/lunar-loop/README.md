# Lunar Loop

法律资料搜索与 RSI 改进闭环的 React + TypeScript 单页面应用。
搜索聊天和流程查看由 React Router 管理，在同一页面文档内切换，复用会话和请求链接。
后端保留为两个独立 Python 服务。

## 安装与启动

首次开发在仓库根目录执行：

```powershell
uv run --locked scripts/setup.py
```

三个终端分别运行：

```powershell
uv run --directory services/legal-search legal
uv run --directory services/rsi-memory rsi
pnpm --dir frontend dev:lunar-loop
```

前端统一使用 `http://127.0.0.1:4318`：

| 路由 | 用途 |
| --- | --- |
| `/search` | 新建/恢复对话、流式回答、总结与引用 |
| `/flows` | 会话执行图、节点输入输出、关联改进与发布结果 |
| `/flows?request=…` | 从搜索回答定位对应请求 |

根路径进入搜索；旧 `/agent`、`/review`、`/flow`、`/chat`、`/memory`、`/evolution` 路由
在客户端跳转至 `/flows` 并保留查询参数。旧的 4317 前端进程不再需要启动。

Vite 将 `/api/legal/*` 代理到 4321 服务的 `/api/*`，将 `/api/rsi/*` 代理到 4319。
代理按目标重写 Host，保留浏览器的真实 Origin；后端继续检查本地访问来源。
更改页面端口时，前端的 `LEGAL_FRONTEND_PORT`、法律服务的 `LEGAL_FRONTEND_PORT`
以及 RSI 的 `FRONTEND_PORT` 应保持一致。默认均为 4318。

生产构建为静态 SPA，需要 Web 服务器将页面路由回退到 `index.html`，
并为上述两个 API 前缀配置反向代理。也可通过 `VITE_LEGAL_API_URL` 和
`VITE_RSI_API_URL` 指定 API 基址。浏览器变量不能包含模型凭证。

## 能力与数据

保留聊天流式预览、最终校验后的引用、会话恢复、流程采集归组、节点详情、
缺失步骤标记、图缩放、改进任务与发布结果。离开搜索路由时取消当前浏览器请求，
返回后从服务端恢复真实状态；浏览器不会自行把未完成回复标为成功。

查看流程和节点不调用模型。显式发起改进可能调用模型，页面会显示原有调用范围说明。
当前搜索材料为原项目的合成演示资料，不应视为真实法律数据库。

运行数据分别保存在 `services/legal-search/.data` 和 `services/rsi-memory/.data`。
迁移时同时保留了 `.data-demo` 的演示证据和本地 `.env` 配置，均不提交 Git。
模型凭证只由后端读取。

## 验证

在仓库根目录执行：

```powershell
pnpm --dir frontend build:lunar-loop
pnpm --dir frontend test:lunar-loop
pnpm --dir frontend test:browser:lunar-loop
uv run --directory services/legal-search python -m unittest discover -s tests -q
uv run --directory services/rsi-memory python -m unittest discover -s tests -q
```

浏览器回归使用临时数据库和模型替身，覆盖流式聊天、流程只读查看、同页改进/发布、
同一文档内路由往返、会话切换/刷新、旧路由和移动端；不调用真实模型。

## 代码入口

- `src/main.tsx`：单一 React 根节点、导航与路由。
- `src/pages/SearchPage.tsx`：聊天状态、流式回复、引用和会话恢复。
- `src/pages/FlowsPage.tsx`：采集轮询、流程图、节点详情和改进任务。
- `src/models`：复用原项目的会话分组与流程模型。
- `src/lib`：SSE 与禁用原始 HTML 的 Markdown 渲染；vendored Markdown 依赖保留许可证。

服务说明：[法律搜索](../../../services/legal-search/README.md)、[RSI](../../../services/rsi-memory/README.md)。
设计与历史验证资料见 [Lunar Loop 文档](../../../docs/lunar-loop/README.md)。
