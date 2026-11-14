# Lunar Loop 前端迁移说明

当前前端为[一个 React SPA](../../frontend/apps/lunar-loop/README.md)，目录为
`frontend/apps/lunar-loop`，使用 React Router 切换 `/search` 和 `/flows`。

原法律搜索聊天逻辑迁入 `src/pages/SearchPage.tsx`，RSI 交互迁入 `src/pages/FlowsPage.tsx`。
会话归组、流程模型、SSE 和 Markdown 的原有协议测试迁入应用的 `tests`。
原静态 HTML、直接 DOM 操作脚本及共用 Node 开发服务器不再作为当前应用入口保留。

开发、构建、类型与测试依赖统一由 `frontend/pnpm-lock.yaml` 管理，使用根目录
`uv run --locked scripts/setup.py` 安装。原两个后端继续采用各自的 `src` 布局、
`pyproject.toml`、`uv.lock` 和独立虚拟环境。

三个应用沿用 pnpm workspace；当前没有引入额外的任务编排工具。
