# Lunar Source 引擎性能基准

## 目的

这组基准用于防止 `wt-lunar-editor` 在长文档上重新出现“每输入一个字符就复制或重算整份 Source 状态”的问题。它不是浏览器产品性能结论，而是可重复执行的工程回归基线。

## 执行方式

```powershell
cd frontend/packages/html-editor
pnpm exec stencil test -- --spec --runInBand --forceExit
```

固定规模用例位于：

```text
src/__tests__/wt-lunar-editor/source/source-performance.spec.ts
```

测试运行在 Stencil Jest/jsdom 环境。耗时受机器负载影响，因此使用宽松的 30 秒防退化阈值；真正稳定的合同是变更规模、结构共享和同步正确性。

## 2026-08-14 基线

| 场景 | 数据规模 | 本次耗时 | 结构性断言 |
|---|---:|---:|---|
| 初始化 | 1000 paragraphs | 711.48 ms | 2001 SourceNodes、1000 element ranges、3000 text spans |
| 编辑最后一个 SourceUnit | 1000 paragraphs | 22.53 ms | 4 个 node changes、node overlay depth 1、1 个 SourceMap overlay、基础 element/text-span 数组同引用 |
| Source Range Fallback | 300 paragraphs | 93.87 ms | 完整重投影 300 element ranges、899 text spans，结果与 PM Doc 全等 |
| Structural join | 300 paragraphs | 25.25 ms | Source 保持 synchronized、node overlay depth 1 |
| Undo + Redo | 1000 paragraphs | 6.11 ms | 正反 map 复用，最终 node overlay depth 3 |

## 已确认的复杂度变化

### 普通 SourceUnit 输入

旧热点：

```text
new Map(document.nodes)              O(全部 SourceNode)
map 全部 elements/textSpans          O(全部 SourceMap binding)
```

当前路径：

```text
SourceNodeMapOverlay                 O(本次变化 key)
SourceMap subtree overlay            O(受影响 SourceUnit)
惰性 position map                    O(本次 StepMap 数量)
```

1000 段文档编辑最后一段时，基础文档有 2001 个 SourceNode，但 mutation 只记录 4 个变化 key。未受影响的 SourceMap 基础数组不复制。

### 结构编辑

结构编译仍需要找到 stable parent、导入新的局部 Source 子树并验证局部 PM 投影，但临时 projection document 现在只从 `rootKey` 遍历可达节点，不再扫描完整 `document.nodes`。Inserted key 的 reserved set 也只记录本批次新 key。

### Undo / Redo

`SourceMutationStep` 保存 forward、inverse、正向 SourceMap 和反向 SourceMap。它们是不可变引用：基础 SourceNode Map 和 SourceMap binding 数组通过 overlay 共享，而不是为每个 history 事件做深拷贝。

两类 overlay 都有上限：

- SourceDocument node overlay：达到 64 层前压平。
- SourceMap subtree overlay：达到 64 个时物化压平。

这避免增量链无限增长，但 history 仍可能持有 inverse 所需的旧状态；产品级内存上限需要结合真实文档和 history depth 决定。

## 仍需产品环境验证

以下内容不应由 Jest 合成基准替代：

- 真实法律 HTML 的初始化和首次渲染。
- 中文 IME 连续输入、长文本粘贴和跨块删除。
- Review Accept/Reject 与 source-only fallback。
- Code/Rich 模式切换和完整导出。
- Chrome Performance/Memory 中的长任务、堆峰值和 history 保留量。

建议至少选择小、中、大三份真实文档，分别执行 5 分钟编辑脚本和 heap snapshot，再为产品定义可接受的 P50/P95 与 history depth。
