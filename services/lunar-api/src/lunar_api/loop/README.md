# Loop

Lunar API 的运行观察、固定评测、反馈改进、发布和记忆模块。生产统一启动 [Lunar API](../../../README.md)，当前前端入口为 `/flows` 与 `/evaluations`，公开 API 统一使用 `/api/rsi`。

## 运行与改进

通过本地 sink 接收 Studio 快照与搜索事件，将两类任务投影到共同的只读运行列表：`GET /api/rsi/runs`、`GET /api/rsi/runs/{id}?application=studio`。接收器校验归属、递增 revision 和完整事件前缀，相同版本重送幂等，旧版本不覆盖新状态，快照与新增事件同事务保存。

Studio/Search 保有源业务记录，Loop 不直接查询其私有数据库。输入输出以有界证据展示，截断带长度与摘要；原轨迹留在所属模块。文档提案的接受只代表编辑器应用，保存 HTML 仍是独立操作，Loop 不执行文档修改。

法律改进通过注入的 Search Runtime 使用原请求与 skill 快照进行重放、验证、发布和回滚。发布检查模型、工具身份、当前 head/revision 与验证来源；进程内调用保留这些业务约束。记忆治理、早期聊天与 Evolution API 仍存在，但不各自对应当前单独页面。

## 固定任务对照

`/api/rsi/evaluations` 提供 catalog、runs、详情与 cancel。Loop 冻结四题合成文档、检查规则和两臂配置，通过 Studio LocalExecutor 调用真实摘要链路；模型只收到固定 input，不收到检查预期。

可比较提示词、服务端配置模型与 direct/map_reduce。direct/direct 四题常规 8 次、最坏 24 次；direct/map_reduce 常规 16 次、最坏 48 次，修复均计数。实验保留预算预留、真实尝试、部分证据和身份，不写用户文档、不发布候选，也不替换现用模型或策略。

只比较两臂都完成的有效配对；缺失、取消和失败不算作零分或平局。不完整实验不产生改善结论，固定规则信号不等于完整语义质量或统计显著性。token 只记录真实 usage，缺失为未知；费用不估算。取消或重启保存部分状态，不自动续跑或重发模型。

模型或 Tools 不可用时本地历史仍可读取，查询不会触发模型调用。独立摘要评测使用 Studio 的模型配置和名单，Loop 自身未配置聊天模型也可调度评测。

## 数据与验证

数据目录由统一 Settings 的 loop 路径提供，SQLite 文件为 `chat-state.sqlite3`，包括记忆、审核、改进、固定实验及 Run/Event 投影。模型默认值来自统一配置，`LOOP_` 前缀覆盖本模块；详细规则见 [Lunar API](../../../README.md#配置与数据)。

```powershell
uv run --directory services/lunar-api pytest tests/loop -q
```

测试使用替身模型与隔离目录；浏览器回归见[Loop 前端](../../../../../frontend/src/modules/loop/README.md)。运行契约见 [Agent Run v1](../../../../../contracts/agent-run-v1/README.md)，固定任务边界见 [Agent Evaluation v1](../../../../../contracts/agent-evaluation-v1/README.md)。
