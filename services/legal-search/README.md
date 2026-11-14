# 法律搜索 Agent 服务

独立的 Python / FastAPI 业务服务，默认端口 **4321**。不导入 `rsi_memory` 包，也不访问 RSI 数据库。

负责：保存聊天会话、理解自由输入与上下文、读取当前已发布 skill、按 skill 调用工具、生成引用总结、保存执行轨迹，以及接收 RSI 通过回归后发布的候选版本。当前是受控演示，仅检索本地十条合成资料，不连接真实法律数据库。

## 启动

首次开发先在仓库根目录运行 `uv run --locked scripts/setup.py`，统一安装依赖与提交钩子。
仅同步本服务时，在本目录运行：

```powershell
uv sync --locked
uv run legal
```

模型配置放 `.env`，参考 `.env.example`。如需复用 RSI 的本地模型配置，可设置 `AI_ENV_FILE=../rsi-memory/.env`，无需复制密钥；支持最多四层配置文件引用，路径相对被引用文件的目录解析。也可直接配置 `AI_GATEWAY_ENDPOINT`、`AI_GATEWAY_TENANT_KEY`、`AI_MODEL`，或 `AI_BASE_URL` / `AI_API_KEY`。模型配置和 `.data` 不提交。

可用环境变量 `LEGAL_SEARCH_PORT`、`LEGAL_FRONTEND_PORT`、`RSI_API_URL` 修改本地端口。默认业务前端为 4318、RSI 后端为 4319。两个服务各自调用模型，业务请求与 RSI 提案使用不同系统指令；本轮比较保持业务模型固定。

## 目录与数据

```text
src/legal_search/
  __main__.py           uv run legal 启动入口
  api/
    application.py      HTTP 接口、执行锁、监控事件重试
  search/
    chat.py             多轮问题理解、上下文、聊天与 skill 执行衔接
    agent.py            业务 Agent 的 skill 执行与总结
    replay.py           原问题重放校验与总结上下文保持
    tools.py            受控 skill、注册工具、合成资料与固定检查
  ai/
    provider.py         模型网关适配与配置读取
  storage/
    repository.py       业务 SQLite、skill、会话、执行记录与 outbox
  core/
    paths.py            服务根目录及配置、数据的路径基准
    protocol.py         HTTP 校验、错误与流式协议
.data/search.sqlite3
tests/                  独立业务及聊天测试
```

依赖关系为 `api → search / ai / storage`；`search` 编排聊天和工具，`ai` 只负责模型通信，`storage` 负责持久化，`core` 提供基础协议。`api/__init__.py` 保留 `legal_search.api:create_app` 入口，目录调整不改变启动命令。工具／总结器摘要规范化了迁移前后的导入路径，仅移动包位置不会让已验证 skill 失效，实际执行代码仍参与校验。

skill 是可执行 JSON 步骤，解释器只调用注册工具，不执行模型生成的任意代码。人可读的 Markdown 说明由实际步骤生成。当前四种工具：`search_documents`、`open_documents`、`check_scope`、`compose_summary`。检索使用真正的 SQLite FTS5，并在业务服务内应用元数据过滤；原文来自固定合成数据。

SQLite 保存 `skills`、`head`、`executions`、`outbox`、`conversations`、`chat_turns`。完成的助手消息、业务执行与待发送事件在同一事务内落盘。RSI 不在线时，业务聊天仍可完成，事件留在 outbox，每三秒重试；RSI 按请求 ID 幂等接收。旧公开搜索幂等迁入单轮会话，内部回归任务不会出现在用户会话列表。

每轮先由模型结合本会话最近最多 12 条完整消息（总计不超过 24,000 字符）理解意图，再调用当前生效 skill。可表达地区、起始年份、合同交付／付款主题；缺少地区、超出资料范围或无法表示的时间条件会澄清。正常检索最多两次模型调用（理解、总结）；无资料只调用理解，问候和澄清不执行检索。历史用于理解指代与表达要求，不能充当法律证据。会话间隔离，不自动继承其他会话条件。

成功请求按 `requestId` 幂等，重读与重复提交不会重新生成；失败保留消息和已取得的部分轨迹，用户可重新发送。重启时未完成回复标为失败，不自动重试外部调用。

每条执行记录带 `executionKind`（公开请求或内部评测），聊天追问另带 `previousRequestId`。RSI 据此区分用户请求与固定回归，并关联纠错消息的上一轮。业务仍全量留痕和上报，分析队列的筛选在 RSI 接收端完成，见[采集筛选规则](../../docs/lunar-loop/流程采集与筛选.md)。

## 接口

| 接口 | 功能 |
| --- | --- |
| `GET /api/state` | 当前业务 skill、模型标识、工具版本、示例任务、最近搜索和会话列表 |
| `POST /api/conversations` | 新建会话 |
| `GET /api/conversations/{id}` | 读取完整会话，不调用模型 |
| `POST /api/chat` | 自由聊天，入参 `conversationId`、`requestId`、`message` |
| `GET /api/chat/requests/{id}` | 按请求编号读取所属会话，兼容旧搜索记录 |
| `GET /api/searches/{id}` | 按请求编号读取公开搜索快照，不重新调用模型 |
| `POST /api/search` | 保留固定任务搜索接口，入参 `taskId`；聊天页使用 `/api/chat` |
| `POST /internal/execute` | RSI 在不发布的情况下执行指定 skill 快照 |
| `POST /internal/replay` | 保留原请求条件和实际提示，使用指定 skill 重放，不修改原聊天 |
| `POST /internal/publish` | 校验模型、工具／资料版本、预期当前版本后发布候选 |
| `POST /internal/rollback` | 恢复当前 skill 的上一版本 |

公开写操作限制本地前端 Origin，内部接口使用本地服务标识并拒绝浏览器 Origin。当前只有单机开发边界，没有生产级服务身份、账号或租户授权。

发布只在本数据库内原子提交，使用当前版本与 revision 防止覆盖后来的变更，并用验证运行 ID 实现发布幂等。与 RSI 的记录提交不构成跨库原子事务；发生网络不确定状态时，RSI 会查询业务版本进行核对。

`LEGAL_DATA_DIR` 可指定独立数据目录，相对路径以服务根目录解析；默认 `.data`。演示环境见[所选请求改进演示](../../docs/lunar-loop/基于真实请求的改进演示.md)。

## 验证与演示

在仓库根目录执行：

```powershell
uv run --directory services/legal-search python -m unittest discover -s tests -q
```

完整流程、另一后端的启动、演示步骤与边界见[双 Agent 闭环说明](../../docs/lunar-loop/双Agent法律搜索闭环.md)。
