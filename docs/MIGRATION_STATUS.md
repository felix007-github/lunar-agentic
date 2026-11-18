# 迁移验收状态

2026-11-18：应用、服务与本地数据迁移完成；本文记录本轮收尾的检查范围。
仓库包含三个前端和五个 Python 服务，安装与启动见[根说明](../README.md)。

## 本轮修复

- Studio 编辑 E2E 切换到 `/human-loop/:id`，SSE E2E 使用真实 Python Orchestrator，移除旧 Node 服务导入。
- 修复检索分块跨越新章节标题，保留原有单块摘要范围断言。
- 接受 AI 修改或保存时更新文档快照，不重新加载编辑器输入，保留撤销历史。
- Raw 视图的自动排版标为干净投影，零编辑往返不生成源码提交或清空 Rich 历史。
- 聊天结果重试同步时保持输入锁定；恢复单次精确文字替换的前后摘要，并纳入 UTF-16 历史预算。
- 节点定位隔离页面补齐 React JSX 和依赖预构建配置；增加统一浏览器回归命令。

Assistant 后续重构：将聊天视图、会话生命周期、提案处理及请求工作流分离，
保留公开导出、文档切换边界、请求取消和 DOM 契约。新增 4 项工作流测试，应用单测由 62 项增至 66 项。

## 验证入口与结果

| 范围 | 结果 | 主要入口 |
| --- | --- | --- |
| 本次变更的提交检查 | 通用检查、ESLint、TypeScript、Ruff 与格式检查通过 | `uv run --locked pre-commit run --files <变更文件>` |
| 三个前端生产构建与类型检查 | 通过 | `pnpm --dir frontend -r --if-present build` |
| Studio 应用单测 | 66 项通过 | `pnpm --dir frontend/apps/lunar-studio test:unit` |
| Studio 编辑器集成 | 335 项通过 | `pnpm --dir frontend/apps/lunar-studio test:editor` |
| Studio 浏览器回归 | 编辑、SSE、节点定位三组通过 | `pnpm --dir frontend test:browser:lunar-studio` |
| Lunar Loop 单测 | 15 项通过 | `pnpm --dir frontend test:lunar-loop` |
| Lunar Loop 浏览器回归 | 聊天、只读流程、改进发布三组通过 | `pnpm --dir frontend test:browser:lunar-loop` |
| Core Service | 57 项通过 | `uv run --directory services/core-service pytest -q` |
| Orchestrator | 140 项通过 | `uv run --directory services/orchestrator pytest -q` |
| DEX API | 2 项通过 | `uv run --directory services/dex-api pytest -q` |
| Legal Search | 21 项通过 | `uv run --directory services/legal-search python -m unittest discover -s tests -q` |
| RSI Memory | 192 项通过 | `uv run --directory services/rsi-memory python -m unittest discover -s tests -q` |

本次检查不升级锁文件中的依赖。测试使用临时数据、内存存储和模型替身；没有重新调用真实模型、
进行真实钱包交易或验收生产部署。Lunar Loop 流程浏览器测试并行检查时曾导航超时，随后单独复验通过。
Core 和 Orchestrator 测试通过时仍有上游 Starlette / httpx 弃用提示，不影响本次结果。

## 数据与历史

运行数据库、上传文件、演示数据和本地 `.env` 继续由 Git 忽略。新克隆不包含本机运行数据。
本次收尾不改写运行数据库；原迁移的数据一致性证据保留在[2026-11-14 记录](archive/migration-and-verification-2026-11-14.md)。
历史记录中的已知摘要失败和旧 E2E 失效说明属于当时状态，本轮已修复。
