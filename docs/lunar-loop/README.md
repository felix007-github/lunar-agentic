# Lunar Loop 设计与研究资料

法律资料搜索与 RSI 流程查看已合并为一个 React + TypeScript 单页面应用。
当前前端位于 `frontend/apps/lunar-loop`，在同一文档内切换 `/search` 与 `/flows`。
应用运行、代理配置和回归入口以[前端说明](../../frontend/apps/lunar-loop/README.md)为准。

## 运行结构

| 模块 | 目录 | 默认地址 |
| --- | --- | --- |
| React SPA | `frontend/apps/lunar-loop` | `http://127.0.0.1:4318` |
| 法律搜索服务 | `services/legal-search` | `http://127.0.0.1:4321` |
| RSI 服务 | `services/rsi-memory` | `http://127.0.0.1:4319` |

首次在仓库根目录运行 `uv run --locked scripts/setup.py`。
分别用 `uv run --directory services/legal-search legal`、
`uv run --directory services/rsi-memory rsi` 和 `pnpm --dir frontend dev:lunar-loop` 启动。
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

业务和 RSI 各自保留 SQLite，通过 HTTP 上报、验证和发布，不共享数据库。
本地数据库位于两个服务各自的 `.data`，演示数据使用 `.data-demo`；这些数据与 `.env` 均不提交。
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
