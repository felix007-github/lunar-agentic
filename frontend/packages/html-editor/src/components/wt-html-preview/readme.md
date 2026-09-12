# wt-html-preview



<!-- Auto Generated Below -->


## Properties

| Property            | Attribute              | Description | Type      | Default     |
| ------------------- | ---------------------- | ----------- | --------- | ----------- |
| `activePageNumber`  | `active-page-number`   |             | `number`  | `undefined` |
| `content`           | `content`              |             | `string`  | `''`        |
| `scrollToPageToken` | `scroll-to-page-token` |             | `number`  | `undefined` |
| `showChangedText`   | `show-changed-text`    |             | `boolean` | `true`      |
| `showPageMarkers`   | `show-page-markers`    |             | `boolean` | `false`     |


## Events

| Event              | Description | Type                  |
| ------------------ | ----------- | --------------------- |
| `pageSectionClick` |             | `CustomEvent<number>` |


## Methods

### `getScrollPosition() => Promise<EditorScrollPosition>`



#### Returns

Type: `Promise<EditorScrollPosition>`



### `restoreScrollPosition(position: EditorScrollPosition) => Promise<void>`



#### Parameters

| Name       | Type                                                                                            | Description |
| ---------- | ----------------------------------------------------------------------------------------------- | ----------- |
| `position` | `{ anchorId?: string; anchorOffset?: number; left?: number; top?: number; topRatio?: number; }` |             |

#### Returns

Type: `Promise<void>`




## Dependencies

### Used by

 - [wt-html-editor](../wt-html-editor)

### Graph
```mermaid
graph TD;
  wt-html-editor --> wt-html-preview
  style wt-html-preview fill:#f9f,stroke:#333,stroke-width:4px
```

----------------------------------------------

*Built with [StencilJS](https://stenciljs.com/)*
