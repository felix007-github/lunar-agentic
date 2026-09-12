# wt-code-editor



<!-- Auto Generated Below -->


## Properties

| Property     | Attribute      | Description | Type      | Default  |
| ------------ | -------------- | ----------- | --------- | -------- |
| `content`    | `content`      |             | `string`  | `''`     |
| `format`     | `format`       |             | `boolean` | `false`  |
| `isShowDiff` | `is-show-diff` |             | `boolean` | `false`  |
| `language`   | `language`     |             | `string`  | `'html'` |
| `readonly`   | `readonly`     |             | `boolean` | `false`  |


## Methods

### `diff() => Promise<void>`



#### Returns

Type: `Promise<void>`



### `formatDocument() => Promise<void>`



#### Returns

Type: `Promise<void>`



### `getCurrentRevealTarget() => Promise<CodeEditorRevealTarget>`



#### Returns

Type: `Promise<CodeEditorRevealTarget>`



### `getUserSelectionVersion() => Promise<number>`



#### Returns

Type: `Promise<number>`



### `getValue(minify?: boolean) => Promise<string>`



#### Parameters

| Name     | Type      | Description |
| -------- | --------- | ----------- |
| `minify` | `boolean` |             |

#### Returns

Type: `Promise<string>`



### `isChanged() => Promise<boolean>`



#### Returns

Type: `Promise<boolean>`



### `layout() => Promise<void>`



#### Returns

Type: `Promise<void>`



### `markClean() => Promise<void>`



#### Returns

Type: `Promise<void>`



### `resetHistory() => Promise<void>`



#### Returns

Type: `Promise<void>`



### `revealTarget(target: CodeEditorRevealTarget) => Promise<boolean>`



#### Parameters

| Name     | Type                                                                              | Description |
| -------- | --------------------------------------------------------------------------------- | ----------- |
| `target` | `{ targetId?: string; targetPath?: HtmlElementPathItem[]; targetText?: string; }` |             |

#### Returns

Type: `Promise<boolean>`



### `setValue(value: string) => Promise<void>`



#### Parameters

| Name    | Type     | Description |
| ------- | -------- | ----------- |
| `value` | `string` |             |

#### Returns

Type: `Promise<void>`




## Dependencies

### Used by

 - [wt-html-editor](../wt-html-editor)

### Graph
```mermaid
graph TD;
  wt-html-editor --> wt-code-editor
  style wt-code-editor fill:#f9f,stroke:#333,stroke-width:4px
```

----------------------------------------------

*Built with [StencilJS](https://stenciljs.com/)*
