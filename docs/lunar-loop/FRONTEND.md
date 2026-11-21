# Lunar Loop 前端集成

当前前端为[一个 React SPA](../../frontend/README.md)，目录为 `frontend`，使用 React Router 切换 `/search`、`/flows`、`/evaluations` 和文档页面。

源码按前端技术职责分类，不保留独立的 Loop 或 Studio 模块树：`pages/` 装配路由，`components/` 展示轨迹和评测证据，`hooks/` 协调 React 状态，`services/` 访问 API，`models/` 处理会话与流程数据，`types/` 定义契约类型。全局和页面样式放在 `assets/styles/`，Markdown 辅助库位于 `utils/markdown/`。目录与放置规则见[源码说明](../../frontend/src/README.md)。

浏览器通过统一 Lunar API 的 `/api/legal` 与 `/api/rsi` 访问搜索和 Loop；Tools 由后端通过 MCP 连接。历史和运行查看不调用模型，新任务、恢复和评测需要显式操作。当前启动与数据规则见[服务开发](../development/services.md)。

根 pnpm 工作区统一管理依赖和锁文件，`tests/loop` 保留单测与浏览器验证集合。详细命令见[前端开发](../development/frontend.md)，设计与历史证据见[Loop 专题索引](README.md)。
