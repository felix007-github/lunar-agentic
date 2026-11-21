# Lunar Loop

统一前端中的法律资料搜索与 RSI 改进模块。
搜索聊天、流程查看和 Studio 由同一个 React Router 管理，在同一页面文档内切换，复用会话和请求链接。
业务后端为 Lunar API 内的 search 与 loop 模块，资料能力由独立 Tools 服务通过 MCP 提供。

## 安装与启动

首次开发在仓库根目录执行：

```powershell
uv run --locked scripts/setup.py
```

统一启动前端、API 与 Tools：

```powershell
pnpm dev:platform --profile loop
```

统一前端使用 `http://127.0.0.1:5000`：

| 路由 | 用途 |
| --- | --- |
| `/search` | 新建/恢复对话、流式回答、总结与引用 |
| `/flows` | 会话执行图、节点输入输出、关联改进与发布结果 |
| `/flows?request=…` | 从搜索回答定位对应请求 |
| `/flows?view=runs` | Studio 与法律搜索的通用任务列表 |
| `/flows?view=runs&application=studio&task=…` | 定位一次文档运行及其步骤、产物和人工处理结果 |

通过公共导航进入搜索，根路径进入 Studio 文件中心；旧 `/agent`、`/review`、`/flow`、`/chat`、`/memory`、`/evolution` 路由
在客户端跳转至 `/flows` 并保留查询参数。旧的 4317 前端进程不再需要启动。

Vite 将整个 `/api` 原样代理到 Lunar API（默认 8000）；搜索路径为 `/api/legal/*`，Loop 路径为 `/api/rsi/*`，法律改进保持 `/api/rsi/legal/*`。通过 `LUNAR_API_PORT` 与 `LUNAR_FRONTEND_PORT` 配置开发 API 和页面端口，或使用启动器对应参数同步设置。

生产构建为静态 SPA，需要页面路由回退与统一 API 反向代理。`VITE_API_URL` 指定公共 API 基址，默认 `/api`；仍可按需覆盖 `VITE_LEGAL_API_URL` 和 `VITE_RSI_API_URL`。浏览器变量不能包含模型凭证。

## 能力与数据

保留聊天流式预览、最终校验后的引用、会话恢复、流程采集归组、节点详情、
缺失步骤标记、图缩放、改进任务与发布结果。离开搜索路由时取消当前浏览器请求，
返回后从服务端恢复真实状态；浏览器不会自行把未完成回复标为成功。

服务重启中断的搜索若已有执行快照，会在原助手消息下显示已保存阶段和“继续执行”。
点击后沿用原请求编号继续处理；刷新、返回页面和网络错误都不会自动重发任务。
模型或执行版本变化、会话已有后续消息时，页面显示不能继续的原因。
普通失败和客户端取消的任务需重新提问；未保存结果的模型步骤在显式恢复时可能重新调用模型。

查看流程和节点不调用模型。显式发起改进可能调用模型，页面会显示原有调用范围说明。
当前搜索材料为原项目的合成演示资料，不应视为真实法律数据库。

通用任务视图只读取 RSI 的 `GET /api/rsi/runs` 和 `/api/rsi/runs/{id}`；轮询与刷新不调用模型，
也不执行编辑操作。Studio 的同一用户轮次下，范围判断、摘要分块和归并属于一个运行；
人工确认是独立步骤。接受显示“已应用到编辑器；文件保存未记录”，不能据此推断文件已保存到 Core。
预览失效与用户拒绝分开展示，摘要、提案预览均作为文本或 JSON 显示，不当成可执行编辑操作。

通用快照使用 [agent-run/v1](../../../../contracts/agent-run-v1/README.md)。Studio 模块在 Loop 投递失败时保留 outbox，
恢复后补齐快照；已保存的文档任务在资料工具离线时仍可查看。
当前页面读取失败时保留上次已加载的记录并显示错误；刷新后以 RSI 持久记录为准。
法律对话视图及原 skill 改进入口独立保留，Studio 任务不提供法律评测或发布按钮。

运行数据默认集中在仓库根 Git 忽略的 `data/`，search 和 loop 使用各自子目录；显式 `DATA_DIR` 可选择独立根。本机已完成集中及旧服务目录清理，原始数据与配置的已验证压缩备份位于 `data/backups/`。迁移、备份后独立清理及路径解析规则见统一后端说明，前端不移动或删除这些数据。模型凭证只由后端读取。

## 验证

`/evaluations` 是独立的固定合成摘要工作台。它冻结数据集、评分器、模型、提示词和执行策略，按题展示两侧实际摘要、确定性检查、证据及模型调用消息。仅显式开始才调用模型；刷新与历史读取不执行摘要。取消或服务中断保留部分证据，不自动重发。它不发布候选、不改变文档或个人记忆；程序指标改善不证明完整语义忠实性或统计显著改善。详见 [Agent Evaluation v1](../../../../contracts/agent-evaluation-v1/README.md)。

在仓库根目录执行：

```powershell
pnpm build
pnpm --dir frontend test:loop
pnpm --dir frontend test:browser:loop
pnpm --dir frontend test:e2e:evaluations
```

浏览器回归使用临时数据库和模型替身，覆盖流式聊天、流程只读查看、同页改进/发布、
同一文档内路由往返、会话切换/刷新、旧路由、移动端，以及服务强制重启后的显式继续执行；不调用真实模型。

## 代码入口

- `frontend/src/main.tsx`、`frontend/src/app`：单一 React 根节点、公共导航与路由。
- 本模块 `pages/SearchPage.tsx`：聊天状态、流式回复、引用和会话恢复。
- 本模块 `pages/FlowsPage.tsx`：采集轮询、流程图、节点详情和改进任务。
- 本模块 `pages/RunsPage.tsx`：通用运行列表、步骤输入输出、产物和用户决定的只读视图。
- 本模块 `pages/EvaluationsPage.tsx`：固定任务对照评测的配置、预算、历史、逐题结果与失败证据。
- 本模块 `components/StepPayload.tsx`：两种流程视图共用的输入输出展示。
- 本模块 `models/`：会话分组与流程模型。
- 本模块 `lib/`：SSE 与禁用原始 HTML 的 Markdown 渲染；vendored Markdown 依赖保留许可证。

后端说明：[Lunar API](../../../../services/lunar-api/README.md)。
Agent 通过 MCP Client 访问[工具服务](../../../../services/tools/README.md)，不由浏览器直接调用。新请求需要 Tools 在线；历史和已完成结果仍可离线查看。
设计与历史验证资料见 [Lunar Loop 文档](../../../../docs/lunar-loop/README.md)。
