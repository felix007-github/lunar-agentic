# Lunar Gateway 共享库

项目后端保持两个服务和一个进程内共享库：[Lunar API](../lunar-api/README.md) 提供业务 HTTP API，默认端口 8000；[Tools](../tools/README.md) 提供 MCP 能力，默认端口 4322；本目录中的 `lunar-gateway` 是共享 Python 库，没有独立启动命令或端口。

发行名称为 `lunar-gateway`，版本为 `0.1.0`，导入命名空间为 `lunar_gateway`。Lunar API 的 Studio 与 Search 模型适配器在业务进程内导入它；Citations 复用 Search 适配及模型调用并发容量。提示词、Agent 编排、业务 API 和持久化留在 Lunar API，MCP 能力留在 Tools。

外部模型 Gateway 指配置中 `AI_GATEWAY_ENDPOINT` 指向的 HTTP 服务。本共享库负责访问该服务，提供 OpenAI-compatible HTTP/SSE 传输、显式配置加载、响应策略和实现指纹。

## 传输与响应策略

调用方显式提供 `GatewayConfig` 和 `ResponsePolicy`。响应策略明确区分字符长度单位、空文本、完成原因、SSE 的 JSON 回退、choice 编号和事件流结束行为。注入的 HTTP client 由调用方管理；库自行创建的 client 使用 `async with` 或 `aclose()` 关闭。

`max_retries` 允许 0—5 次重试，只重试传输错误、超时及 HTTP 408、409、429、5xx；内容校验失败不重试。流式响应通过 HTTP 状态检查后，即使尚未收到正文片段也不再重试。取消异常继续向调用方传播。

HTTP I/O 超时使用 `timeout_seconds`；`total_timeout=True` 额外限制每次尝试的总时长，重试会重新计时。流式读取及 `on_delta` 回调受该时限约束，`yield` 给调用方时不保留活动超时作用域。

`GatewayError` 仅公开错误类别、类型、安全原因和可选的 HTTP 状态。业务适配器决定对外 HTTP 错误结构及本地化消息。`implementation_fingerprint()` 对规范化源码、发行版本和依赖版本计算指纹，不包含配置、凭据或安装路径。

## 配置加载

`load_config(local_env_file, environ=...)` 要求显式指定文件。dotenv 文件内的相对 `AI_ENV_FILE` 引用以声明文件所在目录解析，声明文件中的值覆盖所引用文件；包括入口文件在内，每条引用链最多四个文件，循环引用会失败。

环境变量中的 `AI_ENV_FILE` 指定另一组文件覆盖本地值，其相对路径以进程工作目录解析；普通环境变量最后覆盖。库不会自动发现业务配置文件；Lunar API 负责选择统一配置并区分 Studio、Search 角色。

## 验证与构建

在仓库根目录执行：

```powershell
uv sync --locked --project services/lunar-gateway
uv run --locked --directory services/lunar-gateway pytest -q
uv run --locked --directory services/lunar-gateway ruff check .
uv build --project services/lunar-gateway --offline
```

离线构建要求构建依赖已缓存。上述命令只同步、验证和构建共享库，不启动独立 Gateway 服务，也不会发布产物。
