/* eslint-disable */
/* tslint:disable */
/* auto-generated vue proxies */
import { defineContainer, type StencilVueComponent } from '@stencil/vue-output-target/runtime';

import type { JSX } from '@lpcp/html-editor/dist/components';

import { defineCustomElement as defineWtCodeEditor } from '@lpcp/html-editor/dist/components/wt-code-editor.js';
import { defineCustomElement as defineWtHtmlEditor } from '@lpcp/html-editor/dist/components/wt-html-editor.js';
import { defineCustomElement as defineWtHtmlPreview } from '@lpcp/html-editor/dist/components/wt-html-preview.js';
import { defineCustomElement as defineWtLunarEditor } from '@lpcp/html-editor/dist/components/wt-lunar-editor.js';



export const WtCodeEditor: StencilVueComponent<JSX.WtCodeEditor> = /*@__PURE__*/ defineContainer<JSX.WtCodeEditor>('wt-code-editor', defineWtCodeEditor, [
  'content',
  'readonly',
  'isShowDiff',
  'format',
  'language'
]);


export const WtHtmlEditor: StencilVueComponent<JSX.WtHtmlEditor> = /*@__PURE__*/ defineContainer<JSX.WtHtmlEditor>('wt-html-editor', defineWtHtmlEditor, [
  'content',
  'activePageNumber',
  'scrollToPageToken',
  'richEditorClass',
  'showPageMarkers',
  'showSectionTags',
  'selectionMenuVisible',
  'pageSectionClick',
  'reviewChangeResolved',
  'selectionMenuAction',
  'editorNodeClick',
  'sourceStateChange',
  'sourceExportError',
  'sourceCheckpointChange',
  'aiEditPreviewChange',
  'historyStateChange',
  'selectionFormattingChange'
], [
  'pageSectionClick',
  'reviewChangeResolved',
  'selectionMenuAction',
  'editorNodeClick',
  'sourceStateChange',
  'sourceExportError',
  'sourceCheckpointChange',
  'aiEditPreviewChange',
  'historyStateChange',
  'selectionFormattingChange'
]);


export const WtHtmlPreview: StencilVueComponent<JSX.WtHtmlPreview> = /*@__PURE__*/ defineContainer<JSX.WtHtmlPreview>('wt-html-preview', defineWtHtmlPreview, [
  'content',
  'activePageNumber',
  'scrollToPageToken',
  'showChangedText',
  'showPageMarkers',
  'pageSectionClick'
], [
  'pageSectionClick'
]);


export const WtLunarEditor: StencilVueComponent<JSX.WtLunarEditor> = /*@__PURE__*/ defineContainer<JSX.WtLunarEditor>('wt-lunar-editor', defineWtLunarEditor, [
  'content',
  'sourceVersion',
  'readonly',
  'activePageNumber',
  'scrollToPageToken',
  'editorClass',
  'showPageMarkers',
  'pageSectionClick',
  'reviewChangeResolved',
  'selectionMenuAction',
  'editorNodeClick',
  'sourceStateChange',
  'sourceExportError',
  'aiEditPreviewChange',
  'historyStateChange',
  'selectionFormattingChange'
], [
  'pageSectionClick',
  'reviewChangeResolved',
  'selectionMenuAction',
  'editorNodeClick',
  'sourceStateChange',
  'sourceExportError',
  'aiEditPreviewChange',
  'historyStateChange',
  'selectionFormattingChange'
]);


