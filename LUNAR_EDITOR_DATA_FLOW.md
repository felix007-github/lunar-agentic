# wt-lunar-editor：从 HTML 到编辑、更新与导出的完整数据流

> 本文基于当前 `wt-lunar-editor` 的实际实现编写。目标不是只讲概念，而是用一份贯穿全文的 HTML，展示每个阶段持有什么数据、数据如何转换、一次编辑会修改哪些状态，以及最后为什么还能保留未编辑 HTML 的原始写法。

> 迁移提示（2026-08-14）：段落、标题、直接承载内联内容的列表项/表格单元格和 Math atom 已经优先进入 SourceUnit 局部序列化路径。`li` / `td` / `th` 中的 generated paragraph 仅用于满足 ProseMirror schema，序列化时会自动展开。Review 操作、review 内直接文字编辑和 page marker 仍走各自的安全路径；完整迁移计划和实时进度见 `docs/LUNAR_SOURCE_UNIT_MIGRATION.md`。

> 映射更新（2026-08-14）：SourceUnit 普通编辑不再立即映射整份 `elements/textSpans`。SourceMap 保留结构共享的基础 binding，只追加当前单元的 subtree overlay 与惰性 position map；源码范围回退/复杂结构路径需要完整绝对坐标时再物化。
>
> 编译更新（2026-08-14）：旧 `Text Compiler + projectionChanges` 已删除。无法归属 SourceUnit 的单个纯文本 ReplaceStep 进入 `Source Range Fallback`：对一个 exact SourceTextNode 做 mutation，完整重投影并校验 PM Doc，然后把正/逆 replacement SourceMap 直接放进 `SourceMutationStep`。
>
> 性能更新（2026-08-14）：`SourceDocument.nodes` 已改为 64 层有界 persistent overlay，一次 mutation 只保存变化 key；结构局部投影只遍历临时 root 下的可达子树。固定规模基准见 `docs/LUNAR_SOURCE_PERFORMANCE.md`。

## 1. 先记住结论

Lunar Editor 同时维护三种不同用途的数据：

```text
SourceDocument     HTML 的保真、可修改表示
ProseMirror Doc    用户实际操作的编辑视图
LunarSourceMap     Source 坐标与 ProseMirror 坐标的对照表
```

它们的关系不是三份互相覆盖的 HTML：

```text
HTML
  ↓ 解析
SourceDocument
  ↓ 投影
ProseMirror Doc

用户编辑 ProseMirror
  ↓ Transaction Compiler + SourceMap
SourceMutationStep
  ↓ 同一次 transaction apply
同时得到新的 ProseMirror Doc、SourceDocument 和 SourceMap
```

最重要的架构约束：

1. `lunarSchema` 是固定的 ProseMirror 解析规则，不是根据 HTML 动态生成的 Schema。
2. ProseMirror 是编辑视图，不是最终 HTML 权威。
3. Rich 编辑不会把整个 ProseMirror DOM 重新序列化后覆盖 Source；当前只允许重新序列化受影响的段落、标题、容器单元或 Math atom SourceUnit。
4. ProseMirror 的增量操作优先定位 SourceUnit 并生成局部 Source mutation；无法安全规范化的 source-only/review 内纯文本才进入经完整投影校验的源码范围回退。
5. 最终 HTML 由 `SourceDocument` 序列化产生。
6. 未修改的 Source 子树尽量直接复用原始 HTML 字符串切片。

## 2. 核心对象和职责

| 对象 | 主要数据 | 负责什么 | 不负责什么 |
|---|---|---|---|
| `HtmlEditorSession` | 完整文档 `SourceDocument`、`generation`、checkpoint | 完整 HTML 权威、Code/Rich 切换、版本校验 | 光标、选区、Rich 编辑行为 |
| Rich `SourceDocument` | body HTML、Source 节点、revision | Rich body 的保真可编辑投影 | 完整文档的 `head`、doctype 权威 |
| `ProseMirrorNode` | PM 节点、attrs、文本、marks | 显示、选区、命令、transaction | 属性引号、实体原始写法等字节级保真 |
| `LunarSourceMap` | element ranges、text spans | PM position 与 Source 节点/offset 的转换 | 保存 HTML 内容 |
| `Transaction` | PM Steps、Mapping、selection、meta | 描述一次编辑和位置变化 | 自己决定最终 HTML |
| `SourceMutationStep` | forward、inverse、正向 SourceMap、反向 SourceMap | 把 Source 修改与唯一映射快照带入同一次 PM transaction/history | 直接修改 PM Doc |
| Source Map Plugin | `document`、`sourceMap`、状态、版本 | transaction apply 时同步 Source 状态 | 用户界面渲染 |

## 3. 全局数据流

```mermaid
flowchart TB
    INPUT["Host 输入<br/>body HTML + generation + revision"]

    subgraph INIT["初始化 / 重置"]
        PARSE["parseSourceHtml<br/>HTML → SourceDocument"]
        DOM["createSourceDomProjection<br/>SourceDocument → 临时 DOM + textBindings"]
        SCHEMA["ProseMirrorDOMParser + lunarSchema<br/>DOM → PM Doc"]
        MAP["createLunarSourceMap<br/>Source + PM + bindings → SourceMap"]
        STATE["EditorState<br/>doc + Source Map Plugin + history"]
    end

    subgraph EDIT["用户编辑"]
        RAWTX["原始 PM Transaction"]
        ROUTER["compileLunarSourceTransaction"]
        UNIT["SourceUnit Compiler<br/>局部序列化 + subtree overlay"]
        RANGE["Source Range Fallback<br/>单 exact text span + 全投影校验"]
        REVIEW["Review Compiler"]
        STRUCT["Structural Compiler"]
        SOURCESTEP["SourceMutationStep<br/>forward/inverse + 正反 SourceMap"]
        APPLY["EditorState.apply"]
    end

    subgraph NEXT["apply 后的新状态"]
        NEXT_PM["新 PM Doc"]
        NEXT_SOURCE["新 SourceDocument"]
        NEXT_MAP["新 SourceMap"]
        NEXT_STATUS["synchronized / untracked / conflict"]
    end

    EXPORT["serializeSourceDocument<br/>导出保真 HTML + sourceVersion"]

    INPUT --> PARSE --> DOM --> SCHEMA --> MAP --> STATE
    STATE --> RAWTX --> ROUTER
    ROUTER --> UNIT
    ROUTER -. "unsupported" .-> RANGE
    ROUTER --> REVIEW
    ROUTER --> STRUCT
    UNIT --> SOURCESTEP
    RANGE --> SOURCESTEP
    REVIEW --> SOURCESTEP
    STRUCT --> SOURCESTEP
    SOURCESTEP --> APPLY
    APPLY --> NEXT_PM
    APPLY --> NEXT_SOURCE
    APPLY --> NEXT_MAP
    APPLY --> NEXT_STATUS
    NEXT_SOURCE --> EXPORT
```

## 4. 贯穿全文的 HTML 示例

为了让 Source offset 可以精确复现，下面的实际输入是一行，共 `227` 个 UTF-16 code unit：

```html
<section id="law" data-level = '1'><h2 id="title">Title&nbsp;One</h2><p id="line">Alpha <b id="term" data-kind='defined'>Beta</b> &amp; Gamma</p><ol id="list"><li id="item-1">First</li><li id="item-2">Second</li></ol></section>
```

假设 Host 传给 Rich 的版本为：

```ts
const sourceVersion = {
  generation: 4,
  revision: 12,
};
```

这里故意包含：

- 嵌套 block：`section`、`h2`、`p`、`ol`、`li`。
- inline 自定义映射：`b`。
- 原始属性格式：`data-level = '1'`。
- HTML 实体：`&nbsp;`、`&amp;`。
- 稳定 ID：`law`、`title`、`line`、`term`、`list`、`item-1`、`item-2`。

后续文本编辑操作统一为：

```text
Beta → BeXta
```

也就是在 `Beta` 的 `e` 和 `t` 之间插入 `X`。

---

# 第一部分：初始化

## 5. Host 把什么传给 `wt-lunar-editor`

Stencil 组件接收两个相互配套的输入：

```tsx
<wt-lunar-editor
  content={bodyHtml}
  sourceVersion={{ generation: 4, revision: 12 }}
/>
```

组件第一次加载时调用：

```ts
createLunarEditor(mount, {
  html: content,
  sourceGeneration: 4,
  sourceRevision: 12,
  // ...
});
```

如果 Code 模式、checkpoint 或外部 content 后续重置 Rich，则使用：

```ts
setSourceInput(html, sourceVersion)
```

它最终调用：

```ts
setLunarEditorHtml(view, html, revision, generation)
```

这里必须把 HTML 和版本作为一组输入。不能先更新 HTML、过一帧再更新版本，否则 Rich 内部可能短暂出现“新 HTML + 旧 generation”或“旧 HTML + 新 generation”。

## 6. `projectLunarHtml()`：初始化总入口

核心调用：

```ts
const projection = projectLunarHtml(html, 12);
```

它返回：

```ts
type LunarHtmlProjection = {
  doc: ProseMirrorNode;
  sourceDocument: SourceDocument;
  sourceMap: LunarSourceMap;
};
```

内部步骤：

```text
HTML
  ↓ parseSourceHtml
SourceDocument
  ↓ prepareHtmlForParsing
SourceDomProjection(root + textBindings)
  ↓ ProseMirrorDOMParser.fromSchema(lunarSchema).parse
PM Doc
  ↓ createLunarSourceMap
LunarSourceMap
```

## 7. HTML → SourceDocument

### 7.1 `parse5` 解析

`parseSourceHtml()` 使用 `parse5` 并开启：

```ts
{
  sourceCodeLocationInfo: true,
  onParseError: ...
}
```

Rich body 默认按 fragment 解析：

```ts
parseFragment(source, parserOptions)
```

完整文档会话则可以按 document 模式解析：

```ts
parse(source, parserOptions)
```

### 7.2 SourceDocument 顶层数据

解析结果的形态：

```ts
{
  source: '<section id="law" data-level = \'1\'>...</section>',
  rootKey: 'source:root',
  revision: 12,
  diagnostics: [],
  nodes: ReadonlyMap<string, SourceNode>
}
```

字段意义：

| 字段 | 意义 |
|---|---|
| `source` | 最初解析时的 backing HTML 字符串，供原始切片复用 |
| `rootKey` | Source 树根节点 key |
| `nodes` | 当前可见 SourceNode 的只读索引；初始为 Map，编辑后可以是 persistent overlay |
| `diagnostics` | parse5 recovery 等解析诊断 |
| `revision` | 当前 Source 内容版本；Rich 输入时被设置为 Host 传入的 revision |

注意：

```text
当前 HTML ≠ document.source 字段
当前 HTML = serializeSourceDocument(整个 SourceDocument)
```

编辑后 `document.source` 仍可保持为原始 backing buffer，新的内容由不可变 `nodes` 视图中各节点的当前字段表达。

### 7.3 `nodes` 为什么不是每次都复制整张 Map

初始化解析会创建普通 `Map`。编辑时如果执行：

```ts
new Map(document.nodes)
```

即使只改一个单词，也会复制整份节点索引。当前实现改为 persistent overlay：

```text
初始 Map（2001 nodes）
  ↑ base
overlay #1（本次 set/delete 4 keys）
  ↑ base
overlay #2（下一次少量 changes）
```

读取 `get/has/keys/values/entries` 时，它仍表现为完整 `ReadonlyMap`；只是在内部先查当前 changes，再沿 base 查询。删除使用 tombstone，不会误读到 base 中的旧节点。

overlay 达到 64 层前会压平成新的普通 Map，防止查询链无限增长。Undo/Redo 可以复用旧 overlay 和基础 Map，因此 history 保存的是不可变引用，不是每个事件一份完整节点副本。

### 7.4 Source key 生成规则

当前规则：

```text
有 id 的 element：element:id:<id>
无 id 的 element：element:<tag>@<start>:<end>
text：text@<start>:<end>
comment：comment@<start>:<end>
doctype：doctype@<start>:<end>
隐式节点：<kind>:implicit
新插入节点：inserted:<kind>:<time>:<sequence>
```

例如：

```text
<section id="law">   → element:id:law
<b id="term">        → element:id:term
Beta                  → text@121:125
```

key 的作用是跨越下面几层维持身份：

```text
SourceNode.key
  ↔ DOM WeakMap identity
  ↔ ProseMirror attrs.sourceKey
  ↔ SourceMap.sourceKey
  ↔ SourceMutation.nodeKey
```

### 7.5 实际 Source 树

```text
source:root
└── element:id:law                    section [0,227)
    ├── element:id:title              h2 [35,69)
    │   └── text@50:64                "Title One"
    │
    ├── element:id:line               p [69,145)
    │   ├── text@82:88                "Alpha "
    │   ├── element:id:term           b [88,129)
    │   │   └── text@121:125          "Beta"
    │   └── text@129:141              " & Gamma"
    │
    └── element:id:list               ol [145,217)
        ├── element:id:item-1         li [159,185)
        │   └── text@175:180          "First"
        └── element:id:item-2         li [185,212)
            └── text@201:207          "Second"
```

### 7.6 实际 element range 数据

| Source key | 标签 | sourceRange | startTagRange | endTagRange |
|---|---|---:|---:|---:|
| `element:id:law` | `section` | `[0,227)` | `[0,35)` | `[217,227)` |
| `element:id:title` | `h2` | `[35,69)` | `[35,50)` | `[64,69)` |
| `element:id:line` | `p` | `[69,145)` | `[69,82)` | `[141,145)` |
| `element:id:term` | `b` | `[88,129)` | `[88,121)` | `[125,129)` |
| `element:id:list` | `ol` | `[145,217)` | `[145,159)` | `[212,217)` |
| `element:id:item-1` | `li` | `[159,185)` | `[159,175)` | `[180,185)` |
| `element:id:item-2` | `li` | `[185,212)` | `[185,201)` | `[207,212)` |

`element:id:law` 的实际数据可以简化为：

```ts
{
  key: 'element:id:law',
  kind: 'element',
  origin: 'parsed',
  originalParentKey: 'source:root',
  tagName: 'section',
  namespaceUri: 'http://www.w3.org/1999/xhtml',

  attributes: [
    {
      name: 'id',
      value: 'law',
      sourceRange: { from: 9, to: 17 }
    },
    {
      name: 'data-level',
      value: '1',
      sourceRange: { from: 18, to: 34 }
    }
  ],

  sourceRange:   { from: 0, to: 227 },
  startTagRange: { from: 0, to: 35 },
  endTagRange:   { from: 217, to: 227 },

  childKeys: [
    'element:id:title',
    'element:id:line',
    'element:id:list'
  ],

  originalChildKeys: [
    'element:id:title',
    'element:id:line',
    'element:id:list'
  ]
}
```

这里 Source 不只知道：

```ts
{ 'data-level': '1' }
```

还可以通过 `[18,34)` 回到原始字符串，得到：

```html
data-level = '1'
```

因此属性的单双引号和等号空格可以在未修改时保留。

### 7.7 SourceTextNode：逻辑文本和原始 HTML 区间

标题源 HTML：

```html
Title&nbsp;One
```

解析后的文本逻辑值：

```ts
'Title\u00a0One'
```

对应 SourceTextNode：

```ts
{
  key: 'text@50:64',
  kind: 'text',
  sourceRange: { from: 50, to: 64 },
  value: 'Title\u00a0One',
  originalValue: 'Title\u00a0One'
}
```

不再为每个字符或实体建立 piece。未编辑时，serializer 直接复用整个 `sourceRange`：

```text
document.source[50,64) → "Title&nbsp;One"
```

一旦这个 TextNode 被编辑，只更新连续逻辑字符串 `value`：

```ts
{
  key: 'text@50:64',
  value: 'Title\u00a0One!',
  originalValue: 'Title\u00a0One',
  sourceRange: { from: 50, to: 64 }
}
```

修改后的整个 TextNode 按 HTML 文本规则输出；例如 `&nbsp;` 可以规范化为实际 U+00A0，CRLF 可以规范化为 LF。未编辑 sibling 仍使用自己的原始区间。Undo 把 `value` 恢复为 `originalValue` 后，该节点再次直接复用原始切片，所以原始实体和换行字节也随之恢复。

SourceMap 的 `sourceFrom/sourceTo` 始终是 `value` 内的逻辑 offset，而不是 backing HTML 的绝对 offset；源码绝对范围只在未编辑节点的整体切片复用时使用。

## 8. SourceDocument → 临时 DOM

ProseMirror DOMParser 接收的是 DOM，不是 SourceDocument。因此先调用：

```ts
createSourceDomProjection(sourceDocument)
```

返回：

```ts
type SourceDomProjection = {
  root: DocumentFragment;
  textBindings: readonly {
    node: Text;
    sourceKey: string;
  }[];
};
```

### 8.1 临时注入 element identity

系统序列化 SourceDocument 时临时给每个 element 加属性：

```html
<section
  id="law"
  data-level = '1'
  data-lunar-source-ref="element%3Aid%3Alaw"
>
```

嵌套节点也一样：

```html
<b
  id="term"
  data-kind='defined'
  data-lunar-source-ref="element%3Aid%3Aterm"
>Beta</b>
```

如果用户原始 HTML 已经包含 `data-lunar-source-ref`，系统会自动选择带后缀的临时属性名，避免消费用户属性。

### 8.2 浏览器构造 DOM

```ts
const template = document.createElement('template');
template.innerHTML = temporaryHtml;
```

得到：

```text
DocumentFragment
└── HTMLElement section
    ├── HTMLElement h2
    │   └── Text "Title One"
    ├── HTMLElement p
    │   ├── Text "Alpha "
    │   ├── HTMLElement b
    │   │   └── Text "Beta"
    │   └── Text " & Gamma"
    └── HTMLElement ol
        ├── HTMLElement li
        │   └── Text "First"
        └── HTMLElement li
            └── Text "Second"
```

### 8.3 element key 进入 WeakMap

系统读取临时属性后建立：

```ts
WeakMap<Node, string> {
  sectionDom => 'element:id:law',
  h2Dom      => 'element:id:title',
  pDom       => 'element:id:line',
  bDom       => 'element:id:term',
  olDom      => 'element:id:list',
  li1Dom     => 'element:id:item-1',
  li2Dom     => 'element:id:item-2'
}
```

然后临时属性从 DOM 上删除。它不会进入最终 HTML，也不会成为 `htmlAttrs`。

### 8.4 textBindings

文本节点没有 HTML attribute，因此通过父子顺序和解码后的文本值匹配：

```ts
textBindings = [
  { node: Text('Title\u00a0One'), sourceKey: 'text@50:64' },
  { node: Text('Alpha '),         sourceKey: 'text@82:88' },
  { node: Text('Beta'),           sourceKey: 'text@121:125' },
  { node: Text(' & Gamma'),       sourceKey: 'text@129:141' },
  { node: Text('First'),          sourceKey: 'text@175:180' },
  { node: Text('Second'),         sourceKey: 'text@201:207' }
];
```

这些 binding 用于之后建立 Source text 与 PM text 的坐标关系。

## 9. 临时 DOM 的编辑前预处理

`prepareHtmlForParsing()` 会在交给 PM DOMParser 前做编辑视图预处理，例如：

- 移除 editor artifact 元素。
- 移除 review action UI。
- 规范化 `add/del` 的 block 标记。
- 给容器中的直接 inline 内容添加 PM 需要的 paragraph wrapper。
- 保留需要显式处理的 trailing whitespace。

这一步可能制造只存在于 PM 编辑视图、不存在于 SourceDocument 的辅助节点。

最典型的是：

```html
<li id="item-1">First</li>
```

为了满足当前 PM `list_item` 的 block 内容约束，编辑视图中会变成：

```text
list_item
└── generated paragraph
    └── "First"
```

这个 paragraph：

```ts
{
  sourceKey: null,
  htmlAttrs: {
    'data-lunar-generated-container-paragraph': 'true'
  }
}
```

它是编辑结构，不是新的 Source 权威节点；导出时会被解包。

## 10. 临时 DOM → ProseMirror Doc

固定的 `lunarSchema` 解析 DOM：

```ts
const doc = ProseMirrorDOMParser
  .fromSchema(lunarSchema)
  .parse(domProjection.root);
```

### 10.1 Schema 的作用

Schema 定义 HTML 标签如何映射成编辑语义：

| HTML | PM node type | 关键 attrs |
|---|---|---|
| `<section>` | `preserved_section` | `htmlAttrs`、`sourceKey` |
| `<h2>` | `heading_2` | `htmlAttrs`、`sourceKey` |
| `<p>` | `paragraph` | `htmlAttrs`、`sourceKey` |
| `<b>` | `cnode_inline` | `localName: 'b'`、`htmlAttrs`、`sourceKey` |
| `<ol>` | `cnode_block` | `localName: 'ol'`、`htmlAttrs`、`sourceKey` |
| `<li>` | `list_item` | `htmlAttrs`、`sourceKey` |
| 未知 inline 标签 | `cnode_inline` | 原标签放在 `localName` |
| 未知 block 标签 | `cnode_block` | 原标签放在 `localName` |

`parseAttrs()` 从 DOM 中读取：

```ts
{
  htmlAttrs: readHtmlAttributes(element),
  sourceKey: getDomSourceKey(element) || null
}
```

因此 element identity 可以从 Source 穿过临时 DOM 进入 PM attrs。

### 10.2 实际 PM JSON

```json
{
  "type": "doc",
  "content": [
    {
      "type": "preserved_section",
      "attrs": {
        "htmlAttrs": {
          "id": "law",
          "data-level": "1"
        },
        "sourceKey": "element:id:law"
      },
      "content": [
        {
          "type": "heading_2",
          "attrs": {
            "htmlAttrs": { "id": "title" },
            "sourceKey": "element:id:title"
          },
          "content": [
            {
              "type": "text",
              "text": "Title One"
            }
          ]
        },
        {
          "type": "paragraph",
          "attrs": {
            "htmlAttrs": { "id": "line" },
            "sourceKey": "element:id:line"
          },
          "content": [
            {
              "type": "text",
              "text": "Alpha "
            },
            {
              "type": "cnode_inline",
              "attrs": {
                "htmlAttrs": {
                  "id": "term",
                  "data-kind": "defined"
                },
                "localName": "b",
                "sourceKey": "element:id:term"
              },
              "content": [
                {
                  "type": "text",
                  "text": "Beta"
                }
              ]
            },
            {
              "type": "text",
              "text": " & Gamma"
            }
          ]
        },
        {
          "type": "cnode_block",
          "attrs": {
            "htmlAttrs": { "id": "list" },
            "localName": "ol",
            "sourceKey": "element:id:list"
          },
          "content": [
            {
              "type": "list_item",
              "attrs": {
                "htmlAttrs": { "id": "item-1" },
                "sourceKey": "element:id:item-1"
              },
              "content": [
                {
                  "type": "paragraph",
                  "attrs": {
                    "htmlAttrs": {
                      "data-lunar-generated-container-paragraph": "true"
                    },
                    "sourceKey": null
                  },
                  "content": [
                    { "type": "text", "text": "First" }
                  ]
                }
              ]
            },
            {
              "type": "list_item",
              "attrs": {
                "htmlAttrs": { "id": "item-2" },
                "sourceKey": "element:id:item-2"
              },
              "content": [
                {
                  "type": "paragraph",
                  "attrs": {
                    "htmlAttrs": {
                      "data-lunar-generated-container-paragraph": "true"
                    },
                    "sourceKey": null
                  },
                  "content": [
                    { "type": "text", "text": "Second" }
                  ]
                }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

### 10.3 Source 与 PM 不是同构树

这个 JSON 展示了几个重要差异：

1. Source 的 `<b>` element 在 PM 中是 `cnode_inline`。
2. Source 的 `<ol>` 在 PM 中是 `cnode_block`。
3. PM 为 `li` 添加了没有 sourceKey 的 generated paragraph。
4. `&nbsp;` 在 PM 中只是解码后的 NBSP。
5. `data-level = '1'` 在 PM 中只剩语义值 `{ 'data-level': '1' }`。

所以不能靠 PM Doc 单独恢复原始 HTML 格式。

## 11. 建立初始 LunarSourceMap

输入：

```text
SourceDocument
+ ProseMirror Doc
+ textBindings
```

输出：

```ts
type LunarSourceMap = {
  sourceRevision: number;
  mapRevision: number;
  elements: LunarSourceElementRange[];
  textSpans: LunarSourceTextSpan[];
  diagnostics: LunarSourceMapDiagnostic[];
};
```

### 11.1 初始版本

```ts
{
  sourceRevision: 12,
  mapRevision: 0,
  diagnostics: []
}
```

`sourceRevision` 表示这张 map 对应哪个 SourceDocument revision。

`mapRevision` 表示映射自身更新了多少次。它和内容 revision 不是同一个概念。

### 11.2 element ranges 真实数据

```ts
elements = [
  {
    sourceKey: 'element:id:law',
    nodeType: 'preserved_section',
    pmFrom: 0,
    pmTo: 56
  },
  {
    sourceKey: 'element:id:title',
    nodeType: 'heading_2',
    pmFrom: 1,
    pmTo: 12
  },
  {
    sourceKey: 'element:id:line',
    nodeType: 'paragraph',
    pmFrom: 12,
    pmTo: 34
  },
  {
    sourceKey: 'element:id:term',
    nodeType: 'cnode_inline',
    pmFrom: 19,
    pmTo: 25
  },
  {
    sourceKey: 'element:id:list',
    nodeType: 'cnode_block',
    pmFrom: 34,
    pmTo: 55
  },
  {
    sourceKey: 'element:id:item-1',
    nodeType: 'list_item',
    pmFrom: 35,
    pmTo: 44
  },
  {
    sourceKey: 'element:id:item-2',
    nodeType: 'list_item',
    pmFrom: 44,
    pmTo: 54
  }
];
```

可视化：

```text
section [0,56)
├── heading [1,12)
├── paragraph [12,34)
│   └── b/cnode_inline [19,25)
└── ol/cnode_block [34,55)
    ├── li [35,44)
    └── li [44,54)
```

### 11.3 text spans 真实数据

标题：

```ts
[
  {
    sourceKey: 'text@50:64',
    sourceFrom: 0,
    sourceTo: 5,
    pmFrom: 2,
    pmTo: 7,
    exact: true
  },
  {
    // NBSP
    sourceKey: 'text@50:64',
    sourceFrom: 5,
    sourceTo: 6,
    pmFrom: 7,
    pmTo: 8,
    exact: true
  },
  {
    sourceKey: 'text@50:64',
    sourceFrom: 6,
    sourceTo: 9,
    pmFrom: 8,
    pmTo: 11,
    exact: true
  }
]
```

目标 `Beta`：

```ts
{
  sourceKey: 'text@121:125',
  sourceFrom: 0,
  sourceTo: 4,
  pmFrom: 20,
  pmTo: 24,
  exact: true
}
```

列表：

```ts
{
  sourceKey: 'text@175:180',
  sourceFrom: 0,
  sourceTo: 5,
  pmFrom: 37,
  pmTo: 42,
  exact: true
}

{
  sourceKey: 'text@201:207',
  sourceFrom: 0,
  sourceTo: 6,
  pmFrom: 46,
  pmTo: 52,
  exact: true
}
```

### 11.4 `exact` 的含义

`exact: true` 表示 span 内可以线性换算：

```ts
sourceOffset = span.sourceFrom + pmPosition - span.pmFrom;
```

例如 `Beta`：

```text
PM position 22
  ↓ 0 + 22 - 20
Source offset 2
```

`exact: false` 表示只能知道大致属于哪个 Source text，不能安全推导单一 Source offset。

例如 HTML inline 边界附近的折叠/移动空白可能出现：

```ts
{
  sourceKey: 'text@82:88',
  sourceFrom: 5,
  sourceTo: 6,
  pmFrom: 18,
  pmTo: 26,
  exact: false
}
```

文本 compiler 不会在这种 span 上猜位置；它会返回 `unmapped-text-range`，再让结构 compiler 尝试处理。

## 12. 创建 EditorState

初始化最终形成：

```ts
const sourceState = {
  document: projection.sourceDocument,
  sourceMap: projection.sourceMap,
  sourceGeneration: 4,
  status: 'synchronized',
  diagnostics: []
};

EditorState.create({
  doc: projection.doc,
  plugins: [
    createLunarSourceMapPlugin(sourceState),
    history(),
    mathInputPlugin,
    keymaps,
    decorations,
    targetHighlight
  ]
});
```

此时一个 EditorState 可以概念化为：

```ts
{
  doc: ProseMirrorDoc,
  selection: ProseMirrorSelection,

  pluginState: {
    lunarSourceMap: {
      document: SourceDocument,
      sourceMap: LunarSourceMap,
      sourceGeneration: 4,
      status: 'synchronized',
      diagnostics: [],
      lastOperationId: undefined
    },
    history: { /* PM history */ }
  }
}
```

到这里初始化完成。

---

# 第二部分：一次普通文本编辑

## 13. 用户输入 `X`

用户看到：

```text
Alpha Be|ta & Gamma
```

光标位于 PM position `22`，输入 `X`：

```ts
state.tr.insertText('X', 22)
```

## 14. ProseMirror 先生成普通 ReplaceStep

原始 transaction 的文档 Step：

```json
{
  "stepType": "replace",
  "from": 22,
  "to": 22,
  "slice": {
    "content": [
      {
        "type": "text",
        "text": "X"
      }
    ]
  }
}
```

它只表达：

```text
在 PM 全局坐标 22 插入 X
```

此时还没有表达：

```text
修改哪个 SourceTextNode
修改 SourceTextNode 的哪个 offset
如何保留周围原始 HTML
```

## 15. `dispatchTransaction` 先编译再 apply

EditorView 的 dispatch 链路：

```ts
dispatchTransaction(transaction) {
  const preparedTransaction = compileLunarSourceTransaction(
    view.state,
    transaction
  );

  view.updateState(
    view.state.apply(preparedTransaction)
  );
}
```

因此 PM 原始 transaction 不会直接 apply，而是先经过 Source 编译。

## 16. Transaction Compiler 路由

路由顺序：

```text
1. 已经包含 SourceMutationStep？
   → 原样返回，避免二次编译（Undo/Redo 很重要）

2. 是 review apply transaction？
   → Review Compiler

3. 否则尝试 SourceUnit Compiler
   → 单个段落/标题/li/td/th/Math atom：整个最小单元局部序列化

4. SourceUnit 无法安全归属时尝试 Source Range Fallback
   → 仅接受落在一个 exact text span 内的单 range、纯文本 ReplaceStep；重投影后必须与 PM 结果完全相等

5. 仍不支持？
   → Structural Compiler

6. Structural Compiler 仍不支持？
   → 标记 compileFailure；apply 后 Source 状态进入 untracked
```

贯穿全文的 `Beta → BeXta` 位于普通 paragraph 内，因此当前实现会优先进入 SourceUnit Compiler：整个 `<p id="line">...</p>` 被确定性序列化，其他 sibling 仍按原始字节保留。

## 17. Source Range Fallback 如何定位 Source

这一节说明稀有兜底路径。假设同样的文字位于 review wrapper 内，或同一个可见单元被 HTML comment 分隔，SourceUnit 不能在不丢 source-only 数据的前提下接管整个单元，才使用下面的 exact span 定位。

目标 span：

```ts
{
  sourceKey: 'text@121:125',
  sourceFrom: 0,
  sourceTo: 4,
  pmFrom: 20,
  pmTo: 24,
  exact: true
}
```

原始 PM 范围：

```ts
oldFrom = 22;
oldTo = 22;
```

计算：

```ts
sourceFrom = 0 + 22 - 20; // 2
sourceTo   = 0 + 22 - 20; // 2
```

结果：

```text
PM：     Be|ta
位置：     22

Source： Be|ta
offset：   2
```

### 17.1 编译前校验

Source Range Fallback 会验证：

1. `sourceMap.sourceRevision === sourceDocument.revision`。
2. transaction 只有一个 document-changing Step。
3. Step 是单 range 的 `ReplaceStep`。
4. Slice 是无 mark 的纯文本。
5. 编辑范围完全落在一个 exact text span 内。
6. Source 旧文本与 PM `transaction.before` 旧文本相等。
7. transaction 新范围文本与插入文本相等。
8. mutation 后重新投影得到的完整 PM Doc 与 `transaction.doc` 完全相等。

任何一步失败，都不会偷偷猜测 Source 修改。

## 18. 生成 ReplaceTextMutation

forward mutation：

```ts
{
  type: 'replace-text',
  nodeKey: 'text@121:125',
  from: 2,
  to: 2,
  value: 'X',
  expectedText: ''
}
```

字段含义：

| 字段 | 意义 |
|---|---|
| `nodeKey` | 修改哪个 SourceTextNode |
| `from/to` | SourceTextNode.value 内的逻辑 offset，不是原始 HTML 绝对 offset |
| `value` | 新插入内容 |
| `expectedText` | 乐观并发/陈旧状态校验；应用时这里必须仍是空字符串 |

mutation 被包装为一个 batch：

```ts
{
  operationId: 'source-mutation-<time>-<sequence>',
  mutations: [replaceTextMutation]
}
```

一个 batch 不管包含多少 mutation，只让 SourceDocument revision 增加一次。

## 19. 预应用 mutation，生成 inverse

Source Range Fallback 会先对当前 SourceDocument 预应用 forward，用于验证结果并生成 inverse。

forward 应用后目标文本：

```text
Beta → BeXta
```

自动生成 inverse：

```ts
{
  type: 'replace-text',
  nodeKey: 'text@121:125',
  from: 2,
  to: 3,
  value: '',
  expectedText: 'X'
}
```

inverse 的意义：

```text
如果 offset [2,3) 仍然是 X，就删除它
```

它会进入同一个 SourceMutationStep，供 ProseMirror History 的 Undo 使用。

## 20. 重投影并生成 replacement SourceMap

旧实现会手工生成 text projection change，再分别维护 Source offset 和 PM offset 的 delta。该 API 已删除。

当前实现直接执行：

```ts
const applied = applySourceMutationBatch(sourceDocument, forward);
const projection = projectLunarSourceDocument(applied.document);

if (!projection.doc.eq(transaction.doc)) {
  return unsupported('source-projection-mismatch');
}
```

投影成功后得到完整、内部一致的新 map：

```ts
nextSourceMap = projection.sourceMap;
```

如果本次操作把唯一文本删成空字符串，DOM/PM 投影不会自然产生 Text node。回退路径会额外保留一个普通的零长度 exact span：

```ts
{
  sourceKey: 'text@121:125',
  sourceFrom: 0,
  sourceTo: 0,
  pmFrom: 20,
  pmTo: 20,
  exact: true
}
```

它只用于下一次在同一空位置输入，不是第二套 projection 状态。

## 21. 编译后的 transaction

编译器把自定义 Step 追加到原 transaction：

```text
preparedTransaction.steps
├── ReplaceStep
│   └── 修改 PM Doc：Beta → BeXta
└── SourceMutationStep
    ├── forward mutation
    ├── inverse mutation
    ├── sourceMap
    └── inverseSourceMap
```

`SourceMutationStep.toJSON()` 的核心形态：

```json
{
  "stepType": "lunarSourceMutation",
  "forward": {
    "operationId": "source-mutation-...",
    "mutations": [
      {
        "type": "replace-text",
        "nodeKey": "text@121:125",
        "from": 2,
        "to": 2,
        "value": "X",
        "expectedText": ""
      }
    ]
  },
  "inverse": {
    "operationId": "source-mutation-...",
    "mutations": [
      {
        "type": "replace-text",
        "nodeKey": "text@121:125",
        "from": 2,
        "to": 3,
        "value": "",
        "expectedText": "X"
      }
    ]
  },
  "sourceMap": {
    "sourceRevision": 13,
    "mapRevision": 0,
    "elements": ["新投影的 element ranges"],
    "textSpans": ["新投影的 exact/inexact spans"],
    "diagnostics": []
  },
  "inverseSourceMap": {
    "sourceRevision": 12,
    "mapRevision": 0,
    "elements": ["编辑前 ranges"],
    "textSpans": ["编辑前 spans"],
    "diagnostics": []
  }
}
```

## 22. 为什么 SourceMutationStep 不直接修改 PM Doc

它的 `apply()` 是：

```ts
apply(doc) {
  return StepResult.ok(doc);
}
```

即：对 PM Doc 是 no-op。

原因是职责分离：

```text
ReplaceStep          负责修改 PM Doc
SourceMutationStep   负责携带 Source 修改、inverse 和正反 SourceMap
Source Map Plugin    负责读取 SourceMutationStep 并更新 Source 状态
```

但它们仍然属于同一个 transaction，因此可以进入同一个 history 事件。

## 23. `EditorState.apply()` 时发生什么

### 23.1 PM Doc 应用 ReplaceStep

PM 目标节点：

```diff
{
  "type": "text",
- "text": "Beta"
+ "text": "BeXta"
}
```

PM Node 是不可变数据，因此实际会创建新的目标节点和祖先路径：

```text
新 text "BeXta"
  → 新 cnode_inline
    → 新 paragraph
      → 新 preserved_section
        → 新 doc
```

未受影响的分支可以结构共享。

### 23.2 Source Map Plugin 读取 SourceMutationStep

插件 apply 中执行：

```ts
const sourceSteps = getSourceMutationSteps(transaction.steps);

for (const step of sourceSteps) {
  document = applySourceMutationBatch(
    document,
    step.forward
  ).document;
}
```

### 23.3 SourceDocument 实际变化

revision：

```diff
- 12
+ 13
```

目标文本节点：

```ts
{
  key: 'text@121:125',
  kind: 'text',
  sourceRange: { from: 121, to: 125 },

  value: 'BeXta',
  originalValue: 'Beta'
}
```

以下数据没有改变：

```ts
document.source
// 仍然包含原始的 Beta

textNode.sourceRange
// 仍然是 { from: 121, to: 125 }

textNode.originalValue
// 仍然是 Beta
```

当前文本由一个连续字符串表达：

```text
value = originalValue.slice(0, 2)
      + "X"
      + originalValue.slice(2)
      = "BeXta"
```

其他 Source 节点保持不变：

```ts
text@50:64.value   === 'Title\u00a0One'
text@82:88.value   === 'Alpha '
text@129:141.value === ' & Gamma'
text@175:180.value === 'First'
text@201:207.value === 'Second'
```

物理存储也不会复制所有节点。这个 mutation batch 只在新的 `SourceNodeMapOverlay` 中记录目标 text、被规范化的单元根及必要祖先等少量 set/delete；其余 key 继续从 base Map 读取。

### 23.4 Source Range Fallback 直接采用 replacement SourceMap

PM transaction 自带 Mapping：

```text
在 position 22 插入了 1 个 PM unit
```

回退编译器已经对修改后的 SourceDocument 完整重投影；因此插件不再先 map 旧 ranges，也不再应用单独的 text-span delta，而是直接采用 `SourceMutationStep.sourceMap`。下面的表格是 replacement SourceMap 中可观察到的坐标结果：

element range 前后变化：

| 节点 | 修改前 | 修改后 | 原因 |
|---|---:|---:|---|
| `law` | `[0,56)` | `[0,57)` | 包含插入点，结束位置 +1 |
| `title` | `[1,12)` | `[1,12)` | 在插入点前，不变 |
| `line` | `[12,34)` | `[12,35)` | 包含插入点 |
| `term` | `[19,25)` | `[19,26)` | 包含插入点 |
| `list` | `[34,55)` | `[35,56)` | 在插入点后，整体右移 1 |
| `item-1` | `[35,44)` | `[36,45)` | 整体右移 1 |
| `item-2` | `[44,54)` | `[45,55)` | 整体右移 1 |

规律：

```text
插入点前：不变
包含插入点：pmTo 增长
插入点后：pmFrom/pmTo 一起移动
```

### 23.5 replacement SourceMap 的关键差异

新 map 是从同一个 next SourceDocument 和 next PM Doc 一次性构建出来的，因此 element ranges、text spans 和 diagnostics 天然属于同一 revision：

```text
重新建立 Beta 对应的 BeXta span
重新计算后续 PM range
保留实体、comment 等未编辑 SourceNode 的原始 sourceRange 切片
要求 projection.doc.eq(transaction.doc)
```

目标 span：

```diff
{
  sourceKey: 'text@121:125',
  sourceFrom: 0,
- sourceTo: 4,
+ sourceTo: 5,
  pmFrom: 20,
- pmTo: 24,
+ pmTo: 25,
  exact: true
}
```

后续列表文本只移动 PM 坐标：

```diff
{
  sourceKey: 'text@175:180',
  sourceFrom: 0,
  sourceTo: 5,
- pmFrom: 37,
- pmTo: 42,
+ pmFrom: 38,
+ pmTo: 43,
  exact: true
}
```

```diff
{
  sourceKey: 'text@201:207',
  sourceFrom: 0,
  sourceTo: 6,
- pmFrom: 46,
- pmTo: 52,
+ pmFrom: 47,
+ pmTo: 53,
  exact: true
}
```

### 23.6 最终插件状态

```ts
{
  document: nextSourceDocument,
  sourceMap: {
    sourceRevision: 13,
    mapRevision: 1,
    elements: nextElementRanges,
    textSpans: nextTextSpans,
    diagnostics: []
  },
  sourceGeneration: 4,
  status: 'synchronized',
  diagnostics: [],
  lastOperationId: 'source-mutation-...'
}
```

总结：

| 数据 | 修改前 | 修改后 |
|---|---|---|
| PM text | `Beta` | `BeXta` |
| Source text value | `Beta` | `BeXta` |
| `document.source` | 含 `Beta` | 仍含 `Beta` |
| Source revision | `12` | `13` |
| Map sourceRevision | `12` | `13` |
| Map revision | `0` | `1` |
| Generation | `4` | `4` |
| Status | `synchronized` | `synchronized` |
| 后续 PM ranges | 原位置 | 右移 1 |
| 后续 Source offsets | 原位置 | 不变 |

## 24. 为什么普通输入不需要全量重新投影

普通 paragraph/heading/li/td/th/Math 编辑会先确定一个 SourceUnit。编译器只序列化这个最小单元，并得到：

```text
受影响 SourceUnit 的新 Source 子树
该子树的新 element/text bindings
PM transaction 的 StepMap 三元组
```

SourceMap 不复制整份 binding 数组，而是：

```text
共享旧 elements/textSpans 基础数组
+ 追加一个 subtree replacement overlay
+ 追加一个惰性 position map
```

因此不需要：

```text
重新解析整份 HTML
重新构造完整 DOM
重新遍历完整 PM Doc 收集 element ranges
```

只有 source-only/review 内纯文本回退和部分复杂结构校验会主动支付完整重投影/物化成本。

### 24.1 1000 段文档的一次实际变化规模

固定规模测试编辑最后一个 paragraph，初始数据为：

```text
SourceNodes       2001
element ranges    1000
text spans        3000
```

输入一个字符后的数据为：

```text
node overlay depth           1
node changes                 4
SourceMap subtree overlays   1
基础 element 数组            同一引用
基础 text-span 数组          同一引用
```

这说明普通输入的持久化成本跟“本次修改的 SourceUnit”相关，而不是跟“文档总节点数”线性相关。后续 PM 坐标变化保存在惰性 position map 中，只有查询对应 range/span 时才解析绝对位置。

---

# 第三部分：结构编辑

## 25. 哪些操作不是普通文本编辑

典型结构操作：

- Enter 拆段落。
- Backspace 合并两个段落。
- 跨 block 删除。
- 粘贴 block 节点。
- 插入 inline element。
- 表格、列表等节点结构变化。

它们通常无法表示成：

```ts
replace-text(nodeKey, from, to, value)
```

因此 SourceUnit Compiler 和 Source Range Fallback 都会返回 unsupported，再交给 Structural Compiler。

## 26. 结构编辑示例：拆分段落

输入：

```html
<p id='a' data-x = "1">OneTwo</p><custom>Keep</custom>
```

在 `One|Two` 处执行：

```ts
state.tr.split(4)
```

PM 结果概念上为：

```text
paragraph(sourceKey=element:id:a) "One"
paragraph(sourceKey=新身份)       "Two"
cnode_block(custom)              "Keep"
```

最终 Source HTML：

```html
<p id='a' data-x = "1">One</p><p data-x="1">Two</p><custom>Keep</custom>
```

注意：

- 第一个 paragraph 复用原来的 `element:id:a`。
- 第二个 paragraph 必须分配新的 `inserted:*` sourceKey。
- `id='a'` 不能复制到第二个 paragraph，避免重复 ID。
- 可复用的普通属性 `data-x="1"` 被带到新节点。
- 未受影响的 `<custom>Keep</custom>` 不需要重建 Source。

## 27. Structural Compiler 的详细步骤

### 27.1 从 PM Step Mapping 采样受影响位置

编译器从每个 Step 的 map 中取：

```text
oldFrom - 1
oldFrom
oldFrom + 1
oldTo - 1
oldTo
oldTo + 1
```

然后在 transaction.before 中向上查找最近的、带 `sourceKey` 的 block 节点。

目的：找到结构修改涉及哪些 Source-backed blocks，而不是扫描全部节点。

### 27.2 找 stable parent

对受影响 Source block 的父路径求最近公共稳定父节点：

```text
source root
└── stable parent
    ├── 修改前受影响 child A
    ├── 修改前受影响 child B
    └── 未受影响 sibling
```

拆分顶层 paragraph 时 stable parent 通常是 `source:root`。

嵌套 section 内修改时，stable parent 可能是 `element:id:law`，不必扩大到整个 root。

### 27.3 计算旧 PM 范围和新 PM 范围

从旧 SourceMap 取得 direct affected child 的 element ranges：

```ts
oldFrom = min(affected.pmFrom);
oldTo   = max(affected.pmTo);
```

通过 transaction.mapping 得到：

```ts
newFrom = mapping.map(oldFrom, -1);
newTo   = mapping.map(oldTo, 1);
```

### 27.4 给新 PM 结构规划 Source identity

结构编辑之后：

- 能确认仍是原节点的，保留 sourceKey。
- 新节点分配新的 inserted key。
- 不允许两个 PM 节点占用同一 sourceKey。
- 新拆分节点需要清除不可复制的 `id`。

### 27.5 只序列化受影响的 PM children

选中 stable parent 下受影响的新 PM children：

```ts
replacementChildren
```

把它们临时序列化：

```ts
serializeLunarFragment(Fragment.fromArray(replacementChildren))
```

并临时写入 source identity 属性，以便重新导入时复用旧 key。

### 27.6 把局部 PM HTML 导入 Source 节点

局部 HTML 再经过：

```ts
parseSourceHtml(localHtml)
```

然后转换为下一批 SourceNode：

- 原 key 且 tag/attrs 可复用：保留原 SourceNode identity。
- 新 text：创建 `origin: 'inserted'` 的 SourceTextNode。
- 新 element：创建 `origin: 'inserted'` 的 SourceElementNode。
- 新文本没有 `sourceRange`，因此直接由连续 `value` 序列化，不属于原 backing source。

例如新文本：

```ts
{
  key: 'inserted:text:<time>:<sequence>',
  kind: 'text',
  origin: 'inserted',
  value: 'Two',
  originalValue: 'Two'
}
```

### 27.7 生成 replace-nodes mutation

结构修改通常生成：

```ts
{
  type: 'replace-nodes',
  replacements: [
    {
      key: stableParentKey,
      expected: oldStableParent,
      value: nextStableParent
    },
    {
      key: insertedElementKey,
      expected: undefined,
      value: insertedElement
    },
    {
      key: insertedTextKey,
      expected: undefined,
      value: insertedText
    }
  ]
}
```

`expected` 用于防止 mutation 应用到已经变化的 Source 状态。

### 27.8 只投影结构修改后的局部 Source 子树

编译器创建一个只包含 stable parent 和 replacement children 的 projection document：

```ts
const projectionDocument = createStructuralProjectionDocument(
  applied.document,
  stableParentKey,
  imported.childKeys
);

const projection = projectLunarSourceDocument(projectionDocument);
```

这一步用 Source 重新投影局部 PM 子树，验证：

```text
Source mutation 产生的局部投影
必须等于
用户 PM transaction 产生的目标局部结构
```

如果不相等，返回 `structural-projection-mismatch`，不能宣称同步成功。

### 27.9 局部替换 SourceMap 子树

`replaceLunarSourceMapSubtree()` 执行：

```text
1. 基础 elements/textSpans 数组保持结构共享
2. 追加 transaction.mapping 的惰性 position map
3. 记录 previousSubtreeKeys，并加入局部 projection 的新 ranges/spans
4. 局部 ranges 加 positionOffset 后作为 subtree overlay
5. 查询时跳过被 overlay 替换的旧 binding，并按需解析当前位置
```

为了构建局部 projection 的 text bindings，当前实现只从临时 `rootKey` 沿 `childKeys` 遍历可达子树；即使 projection document 的 `nodes` 共享完整基础索引，也不会扫描所有 `nodes.values()`。overlay 累计到 64 个时再统一物化压平。

结构 SourceMutationStep 会携带：

```ts
{
  forward,
  inverse,
  sourceMap: nextSourceMap,
  inverseSourceMap: oldSourceMap
}
```

因此 Undo/Redo 可以恢复结构 Source 状态和对应 SourceMap。

## 28. 结构编辑的另一个例子：合并段落

输入：

```html
<!--head--><p data-x = '1'>One</p>
<p id="b">Two</p><custom a='x'>Keep&nbsp;Me</custom>
```

在两个 paragraph 边界执行 join 后：

```html
<!--head--><p data-x = '1'>OneTwo</p><custom a='x'>Keep&nbsp;Me</custom>
```

数据上的结果：

- 两个 PM paragraph 合并为一个。
- stable parent 下受影响的两个 Source children 被一个新/复用 Source child 替换。
- 未修改 `<custom>` 继续指向原 SourceNode 和原 sourceRange。
- `Keep&nbsp;Me` 的实体写法不被重写。
- SourceMap 只替换受影响子树的 ranges，后续 ranges 通过 Mapping 移动。

---

# 第四部分：Review 操作

## 29. Accept/Reject 为什么有单独的 compiler

Review 操作包含明确业务语义：

```ts
type LunarReviewSourceTarget = {
  mode: 'remove' | 'unwrap';
  sourceKey: string;
};
```

例如：

```html
<add id="change-1">New</add>
```

接受 add：

```text
unwrap add
→ 保留 New，删除 add wrapper
```

拒绝 add：

```text
remove add
→ wrapper 和 New 一起删除
```

对应 Source mutation：

```text
unwrap → replace-children(parent, 把 wrapper 替换为 wrapper.childKeys)
remove → replace-children(parent, 删除 wrapper key)
```

Review Compiler 会：

1. 校验 target 必须是 `add` 或 `del` element。
2. 根据 mode 生成 remove/unwrap mutation。
3. 应用 mutation。
4. 重新投影并校验 PM review 结果与 Source 结果一致。
5. 生成 SourceMutationStep，并携带 replacement SourceMap。

目前 Review 校验仍可能投影完整 Rich SourceDocument，这是当前可继续优化的性能点。

---

# 第五部分：Undo / Redo

## 30. 为什么 PM 与 Source 能一起 Undo

原始 history 事件里同时存在：

```text
PM ReplaceStep
+ SourceMutationStep(forward/inverse)
```

Undo 时 ProseMirror 反转 Steps：

```text
ReplaceStep.invert()          → PM BeXta 恢复 Beta
SourceMutationStep.invert()   → forward/inverse 对调
```

SourceMutationStep 的 invert：

```ts
new SourceMutationStep(
  old.inverse,
  old.forward,
  old.inverseSourceMap,
  old.sourceMap
)
```

Undo transaction 已经包含 SourceMutationStep，因此 compiler router 会直接返回，不再二次编译。

插件 apply inverse batch：

```text
PM：BeXta → Beta
Source：BeXta → Beta
SourceMap：正向 replacement map → 反向 replacement map
```

Redo 再执行正向 Step。

---

# 第六部分：最终导出

## 31. 导出前状态校验

导出只允许：

```ts
sourceState.status === 'synchronized'
```

否则抛出：

```text
source-state-unavailable
或
source-state-not-synchronized
```

导出 commit：

```ts
{
  html: serializeLunarSourceHtml(sourceState.document),
  sourceVersion: {
    generation: sourceState.sourceGeneration,
    revision: sourceState.document.revision
  },
  lastOperationId: sourceState.lastOperationId
}
```

本例结果：

```ts
{
  html: '<section id="law" data-level = \'1\'><h2 id="title">Title&nbsp;One</h2><p id="line">Alpha <b id="term" data-kind=\'defined\'>BeXta</b> &amp; Gamma</p><ol id="list"><li id="item-1">First</li><li id="item-2">Second</li></ol></section>',
  sourceVersion: {
    generation: 4,
    revision: 13
  },
  lastOperationId: 'source-mutation-...'
}
```

## 32. 序列化为什么能保留原始格式

序列化器先判断节点/子树是否 pristine。

### 32.1 完全未修改的子树

直接返回 backing source slice：

```ts
document.source.slice(
  node.sourceRange.from,
  node.sourceRange.to
)
```

所以未修改的：

```html
data-level = '1'
Title&nbsp;One
&amp;
<ol id="list">...</ol>
```

可以原样复用。

### 32.2 修改过的 text node

修改后的 TextNode 不再尝试拼回字符级原始片段，直接对连续 `value` 做 HTML 文本转义：

```ts
escapeText(node.value, parentTag)
```

本例：

```text
node.value = "BeXta"
serialize  = "BeXta"
```

如果 `value === originalValue` 且节点仍在原 parent 下，serializer 的 pristine 快路径会直接返回 `document.source.slice(sourceRange)`，所以完全未编辑或 Undo 恢复后的实体、空格和换行仍是原始字节。

### 32.3 修改过的 element

如果 element 本身来自原 source 且 start/end tag 可以复用：

```text
原始 start tag
+ 重新序列化的 children
+ 原始 end tag
```

新插入 element 才使用标准生成方式构造 open/close tag。

## 33. Rich commit 回到完整 HtmlEditorSession

`wt-lunar-editor` 只编辑 Rich body 投影。它提交：

```ts
{
  html: '<section>...</section>',
  sourceVersion: {
    generation: 4,
    revision: 13
  }
}
```

`HtmlEditorSession.commitRichEditorSource()` 校验：

```text
commit.generation 必须等于当前 session generation
commit.revision 不能低于当前 authoritative revision
同 revision 下 HTML 不能无版本推进地发生变化
```

通过后只替换完整文档的 body 内容：

```text
完整 document SourceDocument
├── doctype/head 等保持不变
└── body 内容替换为 Rich commit.html
```

所以完整文档权威关系是：

```text
HtmlEditorSession 完整 SourceDocument
  ↓ body HTML + sourceVersion
Rich SourceDocument 工作投影
  ↓ commit body HTML + 同一版本血缘
HtmlEditorSession 合并回完整文档
```

---

# 第七部分：Code → Rich 重置路径

## 34. Code 修改为什么会产生新 generation

Code 模式可以任意改完整 HTML，原有 Source keys、ranges、DOM projection 和 PM positions 都可能全部失效。

因此 Code commit 不是普通 Rich mutation，而是新的 Source 分支：

```text
Code HTML
  ↓ sanitize + parseSessionDocument
新的完整 SourceDocument
  ↓ generation + 1，revision + 1
新的 Rich body projection
```

例如：

```diff
- { generation: 2, revision: 10 }
+ { generation: 3, revision: 11 }
```

旧 generation 的 Rich commit 必须被拒绝，因为它的 sourceKey/range 可能属于旧 HTML 分支。

## 35. Code → Rich 正确同步顺序

正确顺序：

```text
1. 从 CodeMirror 读取完整 raw HTML
2. HtmlEditorSession.enterRichEditor(rawHtml)
3. 重新解析完整文档，产生新 generation/revision
4. 得到新的 body editorHtml + richSourceVersion
5. 调用 richEditor.setSourceInput(editorHtml, richSourceVersion)
6. Rich 内部原子重建 SourceDocument + PM Doc + SourceMap
7. 同步完成后显示 Rich 面板
```

`setLunarEditorHtml()` 会：

```ts
const projection = projectLunarHtml(html, sourceRevision);

const state = EditorState.create({
  doc: projection.doc,
  plugins: view.state.plugins
});

view.updateState(
  state.apply(
    setLunarSourceState(state.tr, {
      document: projection.sourceDocument,
      sourceMap: projection.sourceMap,
      sourceGeneration
    })
  )
);
```

这不是对旧 Rich SourceDocument 做增量 mutation，而是用新输入建立新的投影状态。

## 36. generation 与 revision 的区别

| 字段 | 何时变化 | 含义 |
|---|---|---|
| `generation` | Code 重解析、外部 reset、checkpoint restore 等分支重建 | 是否仍属于同一 Source 血缘 |
| `revision` | Rich mutation、Code commit、checkpoint 等内容推进 | 同一/新血缘内的内容版本 |
| `mapRevision` | SourceMap 被 Mapping/局部投影更新 | 映射本身版本，不是 HTML 内容版本 |

普通 Rich 输入：

```diff
generation: 4 → 4
revision:   12 → 13
mapRevision: 0 → 1
```

Code 重置：

```diff
generation: 4 → 5
revision:   13 → 14
mapRevision: 新投影从 0 开始
```

---

# 第八部分：异常与同步状态

## 37. Source 状态机

```text
synchronized
  ├── 有有效 SourceMutationStep
  │     → synchronized
  ├── docChanged 但无 SourceMutationStep
  │     → untracked
  └── mutation 应用失败且无法恢复
        → conflict
```

### 37.1 synchronized

满足：

```text
PM Doc 与 SourceDocument 投影一致
SourceMap 对应当前 Source revision
```

可以导出。

### 37.2 untracked

PM Doc 改了，但 transaction 没有对应 SourceMutationStep：

```ts
{
  code: 'untracked-transaction',
  message: 'A document-changing transaction had no source mutation step.'
}
```

插件仍会通过 Mapping 移动旧 SourceMap，便于诊断或恢复，但不允许导出，因为 Source 内容没有同步更新。

### 37.3 conflict

SourceMutationStep 存在，但应用时发生：

- `expectedText` 不匹配。
- expected childKeys 不匹配。
- 树出现重复 child、环或多父节点。
- sourceKey 不存在。
- PM/Source 投影无法恢复一致。

则进入 conflict，不允许导出。

### 37.4 自动恢复尝试

插件遇到异常时会重新投影 SourceDocument：

```ts
projection = projectLunarSourceDocument(document)
```

如果：

```ts
projection.doc.eq(transaction.doc)
```

说明 PM 和 Source 实际仍一致，只是增量路径失败，可以用重新生成的 SourceMap 恢复 `synchronized`。

否则保留 `untracked/conflict`，要求恢复最后同步 HTML 或修复编译路径。

---

# 第九部分：一次编辑的完整时序

## 38. 文本输入时序图

```mermaid
sequenceDiagram
    participant U as 用户
    participant V as EditorView
    participant C as Source Range Fallback
    participant M as 当前 SourceMap
    participant PM as PM Doc
    participant SP as Source Map Plugin
    participant SD as SourceDocument
    participant NM as 新 SourceMap

    U->>V: 在 PM position 22 输入 X
    V->>C: ReplaceStep(22,22,"X")
    C->>M: 查询包含 [22,22] 的 exact span
    M-->>C: text@121:125, Source offset 2
    C->>SD: 预应用 replace-text(2,2,"X")
    SD-->>C: next Source + inverse
    C->>C: project(next Source) 并校验 PM Doc
    C-->>V: ReplaceStep + SourceMutationStep(正反 SourceMap)
    V->>PM: apply ReplaceStep
    PM-->>V: Beta → BeXta
    V->>SP: plugin.apply(preparedTransaction)
    SP->>SD: apply forward mutation
    SD-->>SP: revision 12 → 13
    SP->>NM: 采用 replacement SourceMap
    NM-->>SP: sourceRevision=13, mapRevision=1
    SP-->>V: synchronized source state
```

## 39. 每一步输入输出总表

| 阶段 | 输入 | 输出 | 是否改变权威内容 |
|---|---|---|---|
| Host 输入 | body HTML + version | 组件 props | 否 |
| `parseSourceHtml` | HTML string | SourceDocument | 建立 Source 表示 |
| DOM projection | SourceDocument | DOM fragment + bindings | 否 |
| Schema parse | DOM fragment | PM Doc | 否，生成编辑视图 |
| SourceMap create | Source + PM + bindings | ranges/spans | 否 |
| 用户输入 | selection + key input | PM Transaction | 尚未 apply |
| SourceUnit Compiler | transaction + Source + map | 局部 Source mutation + overlay map | 尚未正式 apply；会预应用验证 |
| Source Range Fallback | 单 range 纯文本 transaction + Source + exact span | SourceMutationStep + 完整 replacement SourceMap | 尚未正式 apply；会重投影并验证 PM 全等 |
| EditorState apply | prepared transaction | 新 PM Doc | 是，PM 视图变化 |
| Source Plugin apply | SourceMutationStep | 新 SourceDocument | 是，Source revision 推进 |
| SourceMap update | SourceUnit overlay/position map，或 replacement SourceMap | 新 SourceMap | 坐标变化 |
| Export | synchronized SourceDocument | HTML + version | 否，只读取/序列化 |

---

# 第十部分：阅读代码的推荐顺序

## 40. 初始化链路

1. `wt-lunar-editor.tsx`
   - Stencil props/watchers。
   - `setSourceInput()`。
   - `setEditorHtml()`。
2. `core/lunar-editor.ts`
   - `createLunarEditor()`。
   - `dispatchTransaction()`。
   - `setLunarEditorHtml()`。
3. `core/source/parser.ts`
   - HTML → SourceDocument。
4. `core/source/dom-projection.ts`
   - Source identity → 临时 DOM/WeakMap/textBindings。
5. `core/schema/index.ts`
   - DOM → PM Doc。
   - SourceMap 初始创建。

## 41. 编辑链路

1. `core/source/compile-transaction.ts`
   - SourceUnit/Source Range/Review/Structural 路由。
2. `core/source/source-unit-compiler.ts`
   - 普通编辑的最小 SourceUnit 识别与局部规范化。
3. `core/source/source-range-fallback.ts`
   - source-only/review 内单 exact span 纯文本回退与全投影校验。
4. `core/source/structural-compiler.ts`
   - stable parent、局部导入、局部 SourceMap 替换。
5. `core/source/review-compiler.ts`
   - add/del remove/unwrap。
6. `core/source/source-mutation-step.ts`
   - forward/inverse mutation、正反 SourceMap 和 history 载体。
7. `core/source/source-map-plugin.ts`
   - transaction apply 时更新 Source 状态。
8. `core/source/mutation.ts`
   - 真正修改 Source nodes/value/revision。
9. `core/source/source-map.ts`
   - 惰性 position maps、subtree overlays、物化和查询。
10. `src/__tests__/wt-lunar-editor/source/source-performance.spec.ts`
   - 1000/300 段初始化、普通输入、fallback、结构编辑与 history 基准。

## 42. 导出链路

1. `core/source/export.ts`
   - 同步状态校验和 commit。
2. `core/source/serializer.ts`
   - pristine sourceRange slice、修改后连续 text value、inserted node 序列化。
3. `utils/html-session.ts`
   - Rich body commit 回完整文档、generation/revision 校验。

---

# 第十一部分：最终心智模型

## 43. 用一句话描述每个对象

```text
SourceDocument：保真原稿 + 有界节点 overlay
ProseMirror Doc：编辑白板
SourceMap：坐标对照表
Transaction Compiler：修改翻译器
SourceMutationStep：跟随 PM transaction 的 Source 修改包
Source Map Plugin：同一次 apply 中更新 Source 和 map 的状态机
Serializer：用未编辑原始切片和修改后的连续值生成最终 HTML
```

## 44. 最短数据流

```text
HTML
→ SourceDocument
→ 临时 DOM + source identity
→ lunarSchema 解析成 PM Doc
→ SourceMap
→ EditorState

用户改 PM
→ 原始 PM Transaction
→ Compiler 查询 SourceMap
→ SourceMutationStep
→ 同一次 transaction apply
→ 新 PM Doc + 新 SourceDocument + 新 SourceMap
→ serialize SourceDocument
→ 保真 HTML
```

## 45. 最容易误解的五点

### 误解一：`SourceDocument.source` 就是当前 HTML

错误。编辑后它可以仍是原始 backing buffer。

```text
当前 HTML = serialize(source backing buffer + current nodes view)
```

### 误解二：HTML 会生成一个动态 Schema

错误。`lunarSchema` 固定存在，HTML/DOM 被它解析成 PM Doc。

### 误解三：Source 树和 PM 树一模一样

错误。PM 可以添加 generated paragraph，也会把未知标签转成 cnode。

### 误解四：用户输入后再把整个 PM HTML 覆盖回 Source

错误。普通编辑优先重建最小 SourceUnit；source-only/review 内纯文本才做 exact range mutation + 全投影校验；结构编辑只重建 stable-parent 局部子树。

### 误解五：SourceMap 更新就是重新扫描整棵 PM 文档

错误。SourceUnit transaction 只追加惰性 position map 和受影响 subtree overlay；查询或阈值到达时才物化。源码范围回退和复杂结构路径才可能完整重投影/物化。

---

## 46. 关键源码索引

- `frontend/packages/html-editor/src/components/wt-lunar-editor/wt-lunar-editor.tsx`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/lunar-editor.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/schema/index.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/model.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/parser.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/dom-projection.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/source-map.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/compile-transaction.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/source-unit-compiler.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/source-range-fallback.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/structural-compiler.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/review-compiler.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/source-mutation-step.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/mutation.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/source-map-plugin.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/serializer.ts`
- `frontend/packages/html-editor/src/components/wt-lunar-editor/core/source/export.ts`
- `frontend/packages/html-editor/src/utils/html-session.ts`
