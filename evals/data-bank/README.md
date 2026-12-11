# Data Bank 问答评测

这里是可提交、可复现的合成回归集，不包含真实合同、员工信息或业务文档。涵盖中文与英文、合同、制度、法律示范规则、案例、报告和其他资料，以及同义表达、跨语言、ID／标题问法、跨文档、版本更新、删除和无答案问题。

从仓库根目录运行：

```powershell
uv run --locked scripts/evaluate_rag.py --output .codex-temp/rag-offline.json
uv run --locked scripts/evaluate_rag.py --lexical-only --output .codex-temp/rag-lexical.json
```

默认运行真实的分块、BM25 和 RRF 检索实现，向量通道使用公开的受控概念词典与确定性特征哈希替身，不下载模型、不连接数据库、不读取业务文件，也不调用模型供应商。该模式验证排序、片段定位、修订版与删除隔离等工程行为，不能代表真实 Embedding 的语义召回率或回答质量。`--lexical-only` 使用相同数据和生产词法检索实现作为对照。

默认门槛为证据 `Recall@8 >= 0.65`、证据 `MRR >= 0.65`。请求失败、返回已删除资料、旧版本或不存在的段落均使命令以非零状态退出。可通过 `--k`、`--min-recall` 和 `--min-mrr` 显式调整门槛；报告记录实际 K 和每一题的结果。报告中的 `passed` 表示这些回归约束通过，不表示模型已通过业务验收。

真实供应商验收需先启动并配置 Lunar AI，再显式运行：

```powershell
uv run --locked scripts/evaluate_rag.py --mode live --timeout 15 --output .codex-temp/rag-live.json
```

Live 模式将本目录的合成文档发送给当前已配置的 Lunar AI 及其 Embedding／回答模型，复用内部凭据和每轮 Search 身份 pin；不使用第三方评测云。每次使用独立的 `eval-` scope，不混入业务资料库。首个连接、配置或供应商错误发生后阻断后续调用，报告为 `blocked` 并以非零状态退出，不把离线替身当作真实供应商恢复。`--timeout` 限制每次 RPC 的等待时间。模型调用可能产生供应商费用。

Live 门槛还要求所有引用可定位且摘录逐字存在、所有无答案题明确拒答，以及至少 65% 有答案题返回有效依据（`--min-answer-coverage` 可调整）。辅助事实字面匹配不作为自动通过依据。`gates` 字段保存本次采用的门槛。

指标含义：

| 指标 | 计算口径 |
| --- | --- |
| `recallAtK` | 每题前 K 个片段覆盖的预期 `(itemId, revision, blockId)` 比例，再对有依据题取平均 |
| `documentRecallAtK` | 预期文档及其当前版本的召回率，与片段召回分开报告 |
| `mrr` | 首个命中预期证据段落的倒数排名，对有依据题取平均 |
| `invalidHits` / `forbiddenHits` | 不存在的文档／版本／段落，或明确要求删除的资料命中数量 |
| `citationValidityRate` | Live 回答的引用能否映射到本题当前版本的真实原文块 |
| `verbatimSupportRate` | Live 回答的引用摘录是否逐字存在于其所引原文中 |
| `unanswerableAbstentionAccuracy` | 无答案题是否明确说明缺少依据且未给出引用 |
| `answerableEvidenceRate` | 有答案题是否返回至少一条可定位的当前版本引用 |
| `expectedFactSubstringMatchRate` | 选定事实关键字的字面命中率，仅为辅助指标，不等于答案正确率 |
| `meanRetrievalMs` / `meanTotalMs` | 单次顺序运行的平均延迟，不是并发压测或生产 SLA |

离线模式不运行生成，所有回答相关指标为 `null`／未评测。即使在 Live 模式，引用逐字匹配也只能证明摘录存在，不能证明整段回答被该摘录支持；`semanticFaithfulness` 保持未评测，需补充人工审阅或独立评审模型。ID／标题样例在此验证 AI 证据召回，API 精确选取、权限和业务数据隔离另由集成测试验证。

新增问题时，在 `dataset.json` 中添加 `query`、预期文档当前 `revision` 和 `blockIds`；无答案题设置 `mustAbstain`，不要编造依据。需要更新／删除场景时声明 `snapshots` 补丁并在题目中选择。Gold 标签只用于检索完成后的评分，不发送给检索器或回答模型。
