# Search

Lunar API 的法律资料搜索模块，公开入口为 `/api/legal`，前端为 `/search`。
保留会话、流式回复、引用、受控工具调用、SQLite 执行日志和 LangGraph 中断恢复。
当前资料为合成演示数据，不连接真实法律数据库。

RSI 的采集、重放改进、候选发布与回滚端口已移除。搜索结果在本模块保存，
不创建 outbox，不向其他模块投递事件，也不启动学习或观察任务。

## 接口

| API | 用途 |
| --- | --- |
| `GET /api/legal/state` | 模型、工具状态、当前 skill 与会话列表 |
| `POST /api/legal/conversations` | 创建会话 |
| `GET /api/legal/conversations/{id}` | 读取会话，不调用模型 |
| `POST /api/legal/chat` | 回复与搜索，支持 SSE |
| `GET /api/legal/chat/requests/{id}` | 按请求读取会话 |
| `GET /api/legal/chat/requests/{id}/run` | 读取恢复状态 |
| `POST /api/legal/chat/requests/{id}/resume` | 按服务端快照显式继续执行 |
| `POST /api/legal/search` | 执行固定演示任务 |
| `GET /api/legal/searches/{id}` | 读取已保存结果 |

Tools MCP 提供只读检索能力。执行绑定模型、工具实现和资料身份；身份变化后拒绝直接续跑旧快照。
已有会话、搜索结果和 skill 数据继续读取，删除 RSI 不删除历史数据。

启动和配置见 [Lunar API](../../../README.md)，默认数据位于 `data/search`。

```powershell
uv run --directory services/lunar-api pytest tests/search -q
```
