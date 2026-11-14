# RSI Memory

Lunar Loop 的流程采集、改进验证、发布与记忆服务，默认监听 `127.0.0.1:4319`。
前端已与法律搜索合并为 [Lunar Loop React SPA](../../frontend/apps/lunar-loop/README.md)，
当前流程入口为 `http://127.0.0.1:4318/flows`。

## 当前职责

- 接收 Legal Search 上报的执行记录，按规则采集和筛选。
- 提供会话流程、节点详情、缺失记录和关联改进的查询。
- 将显式改进绑定原请求、快照指纹和审核版本，执行验证后通过 HTTP 发布候选 skill。
- 保存改进经验、任务状态和证据。

业务 skill、业务会话与执行记录由 Legal Search 保管；本服务不直接读取其数据库。
早期聊天、个人记忆、人工审核和评测 API 继续保留，但不各自对应一个当前前端页面。

## 安装与启动

首次在仓库根目录运行 `uv run --locked scripts/setup.py`。
只同步本服务时使用 `uv sync --locked --project services/rsi-memory`。

```powershell
uv run --directory services/rsi-memory rsi
```

命令默认热重载；增加 `--no-reload` 可关闭。服务端口通过 `BACKEND_PORT` 修改。
前端 Origin 由 `FRONTEND_PORT` 配置，默认 4318；只接受本地地址及符合来源校验的操作。
修改前端端口时同步检查 Legal Search 与 Vite 的配置。

## 配置与数据

复制 `.env.example` 为本地 `.env` 后，按需配置：

| 配置 | 用途 |
| --- | --- |
| `AI_GATEWAY_ENDPOINT`、`AI_GATEWAY_TENANT_KEY`、`AI_MODEL` | 模型网关；也支持 `AI_BASE_URL` / `AI_API_KEY` |
| `AI_ENV_FILE` | 引用已有后端配置，凭证不返回浏览器 |
| `LEGAL_SEARCH_URL` | 法律搜索服务地址，默认 `http://127.0.0.1:4321` |
| `RSI_DATA_DIR` | 相对服务根目录的数据目录，默认 `.data` |

SQLite 默认为 `.data/chat-state.sqlite3`；演示数据在 `.data-demo`。
本地配置、数据和 `.cache` 输出不提交。查看已保存流程不调用模型；显式改进和真实模型评测会产生模型调用。

## 目录与验证

```text
src/rsi_memory/
|-- __main__.py          服务启动
|-- api/                 HTTP/SSE 与任务编排
|-- ai/                  模型请求与 Agent 适配
|-- memory/              记忆治理、召回与学习
|-- storage/             SQLite
|-- core/                路径与协议
|-- evaluation/          评测与导入
`-- evolution/           改进、验证与发布
```

从仓库根目录执行离线单元测试：

```powershell
uv run --directory services/rsi-memory python -m unittest discover -s tests -q
```

Lunar Loop 的浏览器回归使用临时数据库和模型替身，命令见[应用说明](../../frontend/apps/lunar-loop/README.md)。
详细的数据表、记忆规则、历史 API、真实评测与用量边界见[记忆治理与评测参考](../../docs/lunar-loop/RSI_MEMORY_REFERENCE.md)。
设计和研究资料见[专题索引](../../docs/lunar-loop/README.md)。
