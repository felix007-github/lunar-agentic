# 文档导航

先按应用和任务查找。安装与启动以根目录和模块 README 为准，研究文档和历史测试记录不作为当前运行说明。

## 安装、运行与维护

| 任务 | 入口 |
| --- | --- |
| 当前迁移验收与验证范围 | [迁移验收状态](MIGRATION_STATUS.md) |
| 了解仓库、统一安装、选择应用 | [根 README](../README.md) |
| 前端命令、依赖和检查范围 | [前端工作区](../frontend/README.md) |
| 后端启动、端口与存储边界 | [服务总览](../services/README.md) |
| 文档审阅与 AI 编辑 | [Lunar Studio](../frontend/apps/lunar-studio/README.md) |
| 钱包实验 | [DEX Lab](../frontend/apps/dex-lab/README.md) |
| 搜索、采集流程与改进闭环 | [Lunar Loop](../frontend/apps/lunar-loop/README.md) |

## Lunar Studio 设计

| 内容 | 文档 |
| --- | --- |
| Source、事务、历史与导出 | [编辑器数据流](../frontend/LUNAR_EDITOR_DATA_FLOW.md) |
| 编辑器产品装配 | [App editor](../frontend/apps/lunar-studio/src/editor/README.md) |
| Assistant 的请求、上下文和提案 | [集成说明](lunar-studio/ASSISTANT_INTEGRATION.md)、[Assistant 模块](../frontend/apps/lunar-studio/src/components/Assistant/README.md) |
| AI 当前能力与边界 | [能力清单](LUNAR_AI_EDITOR_CAPABILITIES.md) |
| 跨运行时协议与样例 | [协议契约](../contracts/lunar-ai-edit-v1/README.md) |
| 大文档性能 | [Source 性能与回归](LUNAR_SOURCE_PERFORMANCE.md) |
| 模型与检索服务 | [Orchestrator](../services/orchestrator/README.md) |

通用编辑器的源码、API 和包内测试在
[web-components](https://github.com/felix007-github/web-components) 维护。
本仓库文档说明业务集成。

## Lunar Loop 设计与研究

[专题索引](lunar-loop/README.md)汇总搜索 Agent、流程采集、反馈改进、记忆与评测资料。
[前端迁移说明](lunar-loop/FRONTEND.md)记录两个静态页面如何合并为 React SPA。
[RSI 记忆治理与评测参考](lunar-loop/RSI_MEMORY_REFERENCE.md)保留当前 UI 未单独暴露的后端能力。

## 历史资料

- [归档索引](archive/README.md)：历史架构、迁移/验证记录与 Excel 任务板。
- [SourceUnit 迁移](LUNAR_SOURCE_UNIT_MIGRATION.md)。
- 智能上下文：[RFC](LUNAR_AI_SMART_CONTEXT_RFC.md)、[阶段记录](LUNAR_AI_SMART_CONTEXT_PROGRESS.md)。
- 全文批次替换：[RFC](LUNAR_AI_BATCH_REPLACE_RFC.md)、[阶段记录](LUNAR_AI_BATCH_REPLACE_PROGRESS.md)。
- 跨段编辑：[阶段记录](LUNAR_AI_CROSS_PARAGRAPH_PROGRESS.md)。
- 混合检索：[RFC](LUNAR_AI_HYBRID_RETRIEVAL_RFC.md)、[阶段记录](LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md)。
- 服务拆分：[阶段记录](SERVICES_ARCHITECTURE_PROGRESS.md)。

历史目录、性能数值、测试数量与验证结论只对应记录时的代码和范围。
当前测试入口查各模块 README，不从旧 Progress 文件复制启动命令。

## 维护约定

1. 根 README 维护仓库地图、统一安装和应用入口。
2. `frontend` / `services` README 维护命令、端口和边界总览。
3. 应用/服务 README 维护自身配置、API 和验证方式；专题文档承载详细设计。
4. 迁移记录与带日期的验收放入归档，不把历史结果当作当前全仓库通过证明。
5. 目录、命令或环境变量变更时，同步检查 README 链接和调用范围。
