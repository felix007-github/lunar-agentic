# Lunar Agentic 服务总览

下列每个目录都是可独立安装和部署的后端服务。各服务不共享运行时环境或依赖
锁文件。

| 服务 | 运行时 | 职责 | 默认端口 |
| --- | --- | --- | ---: |
| `core-service` | Python / FastAPI | 文件、审核案例、持久化 HTML 和领域数据 | 8000 |
| `ai-service` | Node.js / TypeScript / Fastify | AI 对话传输、模型 Provider 编排、编辑提案和可选混合检索 | 8001 |

Core 服务是持久化边界。AI 服务接收带版本的有界编辑器上下文，并返回不可信的
`lunar-ai-edit/v1` 消息或提案。它不存储 SourceDocument，也不直接修改已保存的
HTML。对于超过直接上下文预算的文档，AI 服务可使用多语言 embedding 和 Qdrant
为完整检索目录建立索引，通过 RRF 融合稠密结果与 MiniSearch BM25 结果，并返回
不透明的 chunk ID。浏览器在请求编辑提案前，将这些 ID 展开为当前版本的精确
候选；检索结果永远不是可执行源码坐标。

支持的用户意图、固定 operation 和安全边界，以 canonical
[AI 编辑能力清单](../docs/LUNAR_AI_EDITOR_CAPABILITIES.md)为准。

请在每个服务各自的目录中启动并验证；具体命令和环境变量见对应服务的 README。

在本地使用 HTML AI 编辑时，请在不同终端中分别运行：

```bash
cd services/core-service
uv run core
```

```bash
cd services/ai-service
pnpm dev
```

前端开发配置通过 8001 端口调用 AI 服务。服务 Provider 必须通过环境变量显式
选择；生产环境拒绝使用确定性的测试 Provider。
