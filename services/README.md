# 后端服务

五个独立的 Python / FastAPI 服务，各自维护 `src/<package>`、`pyproject.toml`、`uv.lock` 和 `.venv`。
日常只启动所用应用对应的服务。

## 服务与应用

所有命令从仓库根目录执行；每个服务占用一个终端。

| 服务 | 所属应用与职责 | 默认端口 | 启动命令 |
| --- | --- | --- | --- |
| [Core Service](core-service/README.md) | Lunar Studio：文件、案例和聊天记录 | 8000 | `uv run --directory services/core-service core` |
| [Orchestrator](orchestrator/README.md) | Lunar Studio：模型、提案、校验与检索编排 | 8001 | `uv run --directory services/orchestrator orchestrator` |
| [DEX API](dex-api/README.md) | DEX Lab：健康检查与 Base 配置 | 8002 | `uv run --directory services/dex-api dev` |
| [Legal Search](legal-search/README.md) | Lunar Loop：业务搜索、会话、skill 与执行记录 | 4321 | `uv run --directory services/legal-search legal` |
| [RSI Memory](rsi-memory/README.md) | Lunar Loop：流程采集、改进验证、发布与记忆 | 4319 | `uv run --directory services/rsi-memory rsi` |

## 安装与配置

首次执行根目录的 `uv run --locked scripts/setup.py`。只同步某个服务时：

```powershell
uv sync --locked --project services/dex-api
```

按需参考各服务 `.env.example` 配置本地 `.env`。模型凭证只由后端读取。
Orchestrator、Legal Search 和 RSI 的模型配置彼此独立，不能因一个服务已配置而假设其他服务可用。

Lunar Loop 默认前端为 4318。更改端口时同时检查 Legal Search 的 `LEGAL_FRONTEND_PORT`、
RSI 的 `FRONTEND_PORT` 和前端开发配置；它们的本地 Host/Origin 校验不能被省略。

## 存储边界

| 服务 | 默认本地存储 |
| --- | --- |
| Core Service | `data`：SQLite 元数据和内容文件 |
| Orchestrator | `data`：检索缓存与索引发布记录；可连接外部 Qdrant |
| DEX API | 无钱包或交易持久化 |
| Legal Search | `.data/search.sqlite3` |
| RSI Memory | `.data/chat-state.sqlite3` |

各服务不共享数据库。Legal Search 与 RSI 通过 HTTP 上报、验证与发布；
Orchestrator 通过 Core API 读取和保存聊天记录。本地数据、演示数据库和配置均由 Git 忽略。

## 测试

从仓库根目录按需运行：

```powershell
uv run --directory services/core-service pytest
uv run --directory services/orchestrator pytest
uv run --directory services/dex-api pytest
uv run --directory services/legal-search python -m unittest discover -s tests -q
uv run --directory services/rsi-memory python -m unittest discover -s tests -q
```

具体 API、环境变量、运行限制和清理工具以各服务 README 为准。
