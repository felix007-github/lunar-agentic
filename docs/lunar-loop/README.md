# Lunar Loop 设计与研究资料

法律资料搜索与 RSI 流程查看作为 Loop 模块，与 Studio 共用一个 React + TypeScript 项目。
前端位于 `frontend`，按 pages、components、hooks、services、models 等技术职责组织，在同一文档内切换 `/search`、`/flows` 与文档工作台。
应用运行、代理配置和回归入口以[前端说明](../../frontend/README.md)为准；目录边界见[源码说明](../../frontend/src/README.md)。

## 运行结构

| 模块 | 目录 | 默认地址 |
| --- | --- | --- |
| 统一 React SPA | `frontend` | `http://127.0.0.1:5100` |
| Lunar API（search / loop 模块） | `services/lunar-api` | `http://127.0.0.1:8000` |
| Tools MCP 服务 | `services/tools` | `http://127.0.0.1:4322/mcp` |

首次在仓库根目录运行 `uv run --locked scripts/setup.py`。
随后用 `pnpm dev:platform --profile loop` 统一启动 API、Tools 和前端。
原有两个独立静态前端及共用开发服务器已由 React 组件、路由和 Vite 代理替代。
共享组件样式仍使用已发布的 `@mache-hangar/components`，无需本地构建组件库。

## 业务闭环

1. 在搜索页提问或追问，查看流式预览、最终总结和引用。
2. 从回答中的请求链接进入 `/flows?request=…`，定位同一业务会话的已采集执行步骤。
3. 点击节点查看真实保存的消息、工具输入输出、耗时和采集信息；缺失步骤不推断为成功。
4. 在相应请求发起改进，在流程下拉框查看验证和发布结果。查看记录不调用模型；
   显式改进保留原有最多九次模型调用的范围说明。

当前仅使用本地合成合同交付/付款资料，未接入真实法律数据库。
程序契约验证不等同于真实法律准确性验证。

search 和 loop 模块各自保留 SQLite，通过进程内接口协作，不直接读取另一模块的私有表。
业务数据默认位于仓库根 Git 忽略的 `data/search` 和 `data/loop`；显式 `DATA_DIR` 可选择独立根。本机已完成集中及旧服务目录清理，原始数据与配置的已验证压缩备份位于 `data/backups/`；迁移器保留源与后续旧布局清理是不同操作。独有演示数据存入 `data/demos/from-review/{search,loop}`，受控浏览器评测证据单独存入 `data/reports/browser-evaluations`，不导入主实验库。路径与迁移规则见 [Lunar API](../../services/lunar-api/README.md#配置与数据)。
迁移快照及当时的验证结果见[历史记录](../archive/migration-and-verification-2026-11-14.md)。

## 设计资料

以下文档记录具体阶段的设计、评测与真实验证证据；历史页面及命令以当前前端说明为准。

- [RSI Memory 数据、治理与评测参考](RSI_MEMORY_REFERENCE.md)
- [双Agent法律搜索闭环](双Agent法律搜索闭环.md)
- [基于真实请求的改进演示](基于真实请求的改进演示.md)
- [对话与流程审核平台](对话与流程审核平台.md)
- [案件级记忆](案件级记忆.md)
- [检索补查工作流](检索补查工作流.md)
- [流程采集与筛选](流程采集与筛选.md)
- [真实聊天流程回归](真实聊天流程回归.md)
- [策略进化闭环设计](策略进化闭环设计.md)
- [记忆效果实测记录](记忆效果实测记录.md)
- [记忆效果评测](记忆效果评测.md)
- [记忆更新撤销](记忆更新撤销.md)
- [记忆系统设计与演进记录](记忆系统设计与演进记录.md)
