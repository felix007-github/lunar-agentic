# 法律搜索与对话流程

当前保留法律搜索 `/search` 和对话流程 `/flows`。流程页继续展示业务会话、实际执行步骤、节点输入输出与任务运行详情。

2026-11-27 只移除 RSI 的发起改进、学习、记忆、候选验证与发布功能及其后端任务。
流程查看改为只读 `/api/flows`，直接查询 Search 和 Studio 已保存的执行记录，不调用模型。

```powershell
pnpm dev:platform --profile loop
```

- [前端与测试](../../frontend/README.md)
- [Search API](../../services/lunar-api/src/lunar_api/search/README.md)
- [配置、数据和统一业务服务](../../services/lunar-api/README.md)

本目录其他文档保留早期 RSI 研究过程，相关改进、记忆和发布命令不再可用。
已有 `data/loop` 和历史备份保留，运行时不再读取或写入这些 RSI 数据。
