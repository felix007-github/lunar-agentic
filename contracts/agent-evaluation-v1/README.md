# Agent Evaluation v1

Loop 的独立对照评测：固定同一批合成输入，执行 baseline 与 candidate，保存每题输出、模型尝试和确定性检查，再比较结果。此次任务适配器为 Studio 文档摘要，复用同一 Lunar API 进程内 Studio 模块的真实摘要处理。评测不创建用户文档提案、不修改聊天或记忆、不发布候选。

规范数据为 [studio-summary-v1.json](datasets/studio-summary-v1.json)，结构见 [dataset.schema.json](dataset.schema.json)。运行时使用 `lunar_api.loop` 内打包的同一份副本；测试校验副本与规范一致。未来任务通过独立 adapter 接入各自的输入和检查，不把其他业务结果硬套到摘要指标上。

## 输入与比较条件

数据集由 id、version、完整内容的 SHA-256 标识。每题包含 input 和 checks；只有 input.documentStructure 进入执行器。checks、规则预期、实验得分不发送给模型。四题是公开的固定回归题，不称为未见过的留出集。

每臂冻结 modelId、prompt、strategyId，保存实际公开模型配置、promptHash、执行器指纹、评测器指纹。默认两个模型与策略相同，只比较两段提示词；可分别切换模型或策略。一次更改多个变量时，结果只比较配置组合，不据此给单一变量归因。

- direct：全部固定语义块进入一次真实 summary-chunk。
- map_reduce：按阅读顺序分为两组，分别生成真实分块摘要，再归并；不使用预制中间答案。
- 两种策略均使用 GatewayProvider.summary 的输出和修复校验。评测的模型 HTTP 传输重试关闭；摘要修复仍占用实际调用预算。
- 额外模型仅从服务端同一 Gateway 的 allowlist 选取。浏览器不提供网关地址、密钥或任意模型名。
- 模型别名的远端权重可能变化。记录人工 modelRevision；未声明时为 unspecified，不承诺固定了远端模型权重。temperature、seed 未显式指定时为 null，不伪装为确定性生成。

默认 direct 对 direct 的四题、一次重复，最坏调用上限为 24。direct 对 map_reduce 最坏为 48。实际没有修复时分别为 8 和 16 次。重复范围为 1—3 次，总预算最多 160。预算包括每一次实际发送的模型 HTTP 请求，不仅仅统计业务 RPC。

## 证据与结论

每题的两臂共用相同 inputHash，执行顺序按题目及重复次数交替。报告保存原始合成输入、实际模型消息、分块／归并／修复尝试、真实响应或显式截断预览、耗时、可得 usage、逐项检查和错误。

确定性规则包含结构、非空、英文基础信号、指定事实／条件／否定覆盖，以及有限的日期和金额边界。日期边界只识别 ISO 日期，金额边界只识别 USD 或 $ 后的数字；字符串命中不能证明完整语义忠实性。所有 qualityConclusion 均为 not_established。

比较只使用两臂均完整的有效配对。调用失败、未执行、取消或中断不能当作零分，也不能算有效平局。缺少配对时结论 incomplete；任一关键检查从通过变为失败时，不得宣称 improved。均分、通过率、耗时和改善／退步题数均是本固定集的描述性统计，不提供统计显著性结论或自动发布判断。

只有网关真实返回的 usage 才记录 token；缺失时为 null。货币成本没有可验证的定价输入，始终为 null。不能按字符数伪造 token 或费用。网络异常时无法确认网关实际完成了多少调用，预算保留该次执行的最坏上限，不记为零调用。

## 公共 API（Lunar API 的 Loop 模块）

- GET /api/rsi/evaluations/catalog：固定数据集、评测器、执行器能力、模型列表、策略、默认配置与限制；不调用模型，执行器不可用时保留本地信息。
- POST /api/rsi/evaluations/runs：显式创建一次实验，返回 202 和 {run}。
- GET /api/rsi/evaluations/runs：返回 {items: [...]}，最近 30 条简要历史。
- GET /api/rsi/evaluations/runs/{id}：完整冻结配置、进度、逐题证据与比较报告。
- POST /api/rsi/evaluations/runs/{id}/cancel：空对象，取消后保留部分结果；终态幂等返回 {run}。
- POST /api/rsi/evaluations/import 保留原记忆评测导入语义。

启动请求只允许：

    {
      requestId,
      datasetId,
      datasetHash,
      evaluatorFingerprint,
      executorFingerprint,
      baseline: {modelId, prompt, strategyId},
      candidate: {modelId, prompt, strategyId},
      repetitions,
      maxCalls
    }

同 requestId 与相同请求返回原实验，不重复调用模型；不同请求冲突返回 409。已完成请求的重送在依赖离线时也能读缓存。新实验的身份过期返回 409，执行器或模型不可用返回 503。maxCalls 须覆盖所有题目、重复次数和两臂策略的最坏分配。

EvaluationRun 主结构：

    {
      schemaVersion: "agent-evaluation/v1",
      id, requestId, revision, createdAt, startedAt?, finishedAt?,
      status: "queued" | "running" | "completed" | "failed" | "cancelled" | "interrupted",
      stage, configFingerprint,
      dataset: {id, title, version, hash, cases},
      evaluator: {version, fingerprint},
      executor,
      baseline: {modelId, prompt, strategyId, promptHash, model},
      candidate: {modelId, prompt, strategyId, promptHash, model},
      repetitions,
      budget: {maxCalls, knownModelCalls, unknownCallUpperBound, reservedCalls},
      pairs: [{
        id, caseId, title, repeat, inputHash, input,
        order: ["baseline", "candidate"] 或逆序,
        baseline: Arm, candidate: Arm,
        comparison: {status, scoreDelta, criticalRegressions: [checkId]}
      }],
      summary,
      error?: {code, message}
    }

Arm 包含 status（pending/running/completed/failed/cancelled/interrupted）、reservedCalls、execution 或 null、evaluation 或 null，以及可选 error。evaluation 保存 passed、score 与 checks（id、label、passed、critical、evidence）。summary 记录 totalPairs、validPairs、improved、regressed、tied、failedPairs、pendingPairs、criticalRegressions 数量及两臂指标；conclusion 为 improved/regressed/tied/incomplete/not_started，qualityConclusion 为 not_established。

budget.reservedCalls 是当前正在执行的调用预留上限；可信结果后转为真实 knownModelCalls，无法确认的中断则转为 unknownCallUpperBound。任何时刻已知调用、未知上限与在途预留之和不得超过 maxCalls。每次预留先持久化，再调用执行器。

## 本地执行器接口（Studio）

Loop 通过注入的 `LocalExecutor` 调用异步 `catalog()` 与 `execute(body)`，直接复用 Studio 业务摘要代码。生产没有 `/internal/evaluations/*` 模块间 HTTP 路由，也不再依赖 `ORCHESTRATOR_URL`。浏览器只访问上面的 Loop API；执行路径绕开 documents、聊天、用户 RunStore 与人工确认，不改变在线模型或策略。

Catalog 返回：

    {
      schemaVersion: "studio-evaluator/v1", fingerprint,
      models: [{id, label, model, revision, configured, fingerprint}],
      strategies: [{id: "direct" | "map_reduce", label, maxCalls: 3 | 9}],
      maxPromptChars: 1600, timeoutSeconds: 120,
      parameters: {transportRetries: 0, temperature: null, seed: null}
    }

Execute 请求：

    {
      executionId, caseId, inputHash,
      expectedExecutorFingerprint, expectedModelFingerprint,
      input: {documentStructure},
      variant: {modelId, prompt, strategyId},
      maxCalls
    }

输入最多 16 块、16000 个文本字符；一次执行最多 9 次模型 HTTP 尝试，并有整体 120 秒期限。预算在真实发送之前检查。用户显式取消或进程关闭时，取消会向执行中的模型请求及子步骤传播；取消不代表网关没有计费。创建实验后切换页面不会自动终止后台实验。

执行开始后的模型／格式失败返回带证据的 failed 结果；预检通过带 status/code/message 的领域异常表达 400、409、503，由 Loop 适配并保存。完成与失败沿用相同证据结构：

    {
      executionId, caseId, inputHash, executorFingerprint, modelFingerprint,
      status: "completed" | "failed",
      summary: {title?, overview, keyPoints} | null,
      attempts: [{
        index, stage, status, startedAt, elapsedMs, messages,
        output: {text, truncated, originalCharacters, sha256} | null,
        usage: {inputTokens, outputTokens, totalTokens} | null
      }],
      metrics: {modelCalls, elapsedMs, inputTokens, outputTokens, totalTokens, cost: null},
      error?: {code, message}
    }

inputHash 统一使用排序键、紧凑分隔符、非 ASCII 转义关闭、有限数值的 UTF-8 JSON SHA-256。指纹和结果身份在两侧校验；配对不混用执行器、模型或评测器版本。实际消息不包含 expected checks；headers、密钥和认证配置不写入证据。

## 生命周期与边界

实验先写入 Loop 模块的 SQLite 表再启动后台任务；不会持有聊天锁。当前单实例内只允许一个新评测实验运行。刷新、列表、详情和切换路由都只读，不调用模型。用户取消保存 cancelled；进程关闭或重启将未完成实验及在途臂标为 interrupted，保留结果和未知调用上限，不自动重发。需要再次比较时显式创建新实验。

评测记录与 agent-run/v1 的用户运行、法律改进运行是不同概念。此次没有发布按钮，不修改 Evolution head、Legal skill、用户文档、个人记忆，也不把实验结果伪装成用户接受提案。
