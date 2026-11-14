# lunar-agent 服务总览

下列每个目录都是可独立安装和部署的后端服务。各服务不共享运行时环境或依赖
锁文件。

| 服务 | 运行时 | 职责 | 默认端口 |
| --- | --- | --- | ---: |
| `core-service` | Python / FastAPI / uv | 文件、审核案例、持久化 HTML 与聊天记录 | 8000 |
| `orchestrator` | Python / FastAPI / uv | 对话、编辑提案、摘要、consolidation 校验与混合检索 | 8001 |
| [`dex-api`](dex-api/README.md) | Python / FastAPI / uv | DEX 钱包工作台的健康检查和 Base 配置 | 8002 |

[`orchestrator`](./orchestrator/README.md) 使用独立的 uv 项目、缓存数据库和 Qdrant
集合。原 Node 服务的全部 HTTP 能力已迁入，前端保留原 8001 地址即可连接新服务。
原 Node 服务目录已删除，当前三个后端服务均使用独立 uv 项目，运行时不依赖 Node。
聊天历史继续保存在 Core；新检索集合首次使用需重建索引。

Core 服务是持久化边界。Orchestrator 接收带版本的有界编辑器上下文，并返回不可信的
`lunar-ai-edit/v1` 消息或提案。它不存储 SourceDocument，也不直接修改已保存的
HTML。对于超过直接上下文预算的文档，Orchestrator 可使用多语言 embedding 和 Qdrant
为完整检索目录建立索引，通过 RRF 融合稠密结果与 BM25+ 词法结果，并返回
不透明的 chunk ID。浏览器在请求编辑提案前，将这些 ID 展开为当前版本的精确
候选；检索结果永远不是可执行源码坐标。

浏览器编辑器由基础 core、通用 React 适配器和 App 产品插件组成；服务只接收
带版本的上下文/检索目录，不执行 React 或编辑内核。完整链路见
[编辑器数据流](../frontend/LUNAR_EDITOR_DATA_FLOW.md)，文档入口见[导航](../docs/README.md)。

支持的用户意图、固定 operation 和安全边界，以 canonical
[AI 编辑能力清单](../docs/LUNAR_AI_EDITOR_CAPABILITIES.md)为准。

请在每个服务各自的目录中启动并验证；具体命令和环境变量见对应服务的 README。

在本地使用 HTML AI 编辑时，请在不同终端中分别运行：

```bash
cd services/core-service
uv run core
```

```bash
cd services/orchestrator
uv sync --locked
uv run orchestrator
```

前端开发配置通过 8001 端口调用 Orchestrator。模型 Provider 通过环境变量显式
选择，运行时只支持 `none` / `gateway`；确定性 Provider 仅用于测试注入。
