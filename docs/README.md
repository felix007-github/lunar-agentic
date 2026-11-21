# 文档导航

安装与启动以根 README、服务总览及当前模块说明为准。研究资料与历史验收记录只说明记录时的版本。

## 当前运行与架构

| 任务 | 入口 |
| --- | --- |
| 仓库、安装、应用入口 | [根 README](../README.md) |
| 模块化业务后端与外部能力边界 | [架构说明](ARCHITECTURE.md) |
| 默认三个进程、端口与验证 | [后端开发](development/services.md)、[services 总览](../services/README.md) |
| 唯一业务 API、配置与数据位置 | [Lunar API](../services/lunar-api/README.md) |
| 文件、案例与聊天存储 | [documents](../services/lunar-api/src/lunar_api/documents/README.md) |
| 文档模型、提案、人工处理与检索 | [studio](../services/lunar-api/src/lunar_api/studio/README.md) |
| 搜索 Agent、MCP 与 checkpoint | [search](../services/lunar-api/src/lunar_api/search/README.md) |
| 运行、固定评测、改进与记忆 | [loop](../services/lunar-api/src/lunar_api/loop/README.md) |
| 独立 MCP 服务及发行验收 | [Tools](../services/tools/README.md) |
| 进程内模型 HTTP/SSE 库 | [Lunar Gateway](../services/lunar-gateway/README.md) |
| 统一前端命令与检查 | [前端开发](development/frontend.md) |

## 产品与契约

| 内容 | 入口 |
| --- | --- |
| 前端职责、页面与编辑器装配 | [源码目录](../frontend/src/README.md)、[页面](../frontend/src/pages/README.md)、[App editor](../frontend/src/editor/README.md) |
| Source、事务、历史与导出 | [编辑器数据流](lunar-studio/EDITOR_DATA_FLOW.md) |
| AI 助手上下文和提案 | [集成说明](lunar-studio/ASSISTANT_INTEGRATION.md)、[Assistant](../frontend/src/components/assistant/README.md) |
| 搜索、流程与评测页面 | [统一前端](../frontend/README.md)、[Loop 专题](lunar-loop/README.md) |
| 公共编辑协议 | [Lunar AI Edit v1](../contracts/lunar-ai-edit-v1/README.md) |
| 跨应用执行记录 | [Agent Run v1](../contracts/agent-run-v1/README.md) |
| 固定任务、模型／提示词／策略对照 | [Agent Evaluation v1](../contracts/agent-evaluation-v1/README.md) |
| AI 能力与大文档性能 | [能力清单](LUNAR_AI_EDITOR_CAPABILITIES.md)、[性能与回归](LUNAR_SOURCE_PERFORMANCE.md) |
| DEX 独立实验 | [DEX](../experiments/dex/README.md) |

通用编辑器源码与包内测试在独立 [web-components](https://github.com/felix007-github/web-components) 仓库维护。

## 设计参考与历史证据

[Loop 专题索引](lunar-loop/README.md)包含记忆治理、搜索和改进流程研究，其中旧端口、服务拆分和命令描述属于当时版本。当前统一业务 API 的入口以本页上方的运行说明为准。

- [历史迁移验收](MIGRATION_STATUS.md)、[归档索引](archive/README.md)。
- [SourceUnit 迁移](LUNAR_SOURCE_UNIT_MIGRATION.md)。
- 智能上下文：[RFC](LUNAR_AI_SMART_CONTEXT_RFC.md)、[阶段记录](LUNAR_AI_SMART_CONTEXT_PROGRESS.md)。
- 全文批次替换：[RFC](LUNAR_AI_BATCH_REPLACE_RFC.md)、[阶段记录](LUNAR_AI_BATCH_REPLACE_PROGRESS.md)。
- 跨段编辑：[阶段记录](LUNAR_AI_CROSS_PARAGRAPH_PROGRESS.md)。
- 混合检索：[RFC](LUNAR_AI_HYBRID_RETRIEVAL_RFC.md)、[阶段记录](LUNAR_AI_HYBRID_RETRIEVAL_PROGRESS.md)。
- [早期服务架构阶段记录](SERVICES_ARCHITECTURE_PROGRESS.md)。

历史路径、性能数值、测试数量与通过结论不代表当前全仓状态。当前入口文档维护实际目录、配置、命令和限制；带日期的验收与研究保留其证据语境，不当作启动手册。
