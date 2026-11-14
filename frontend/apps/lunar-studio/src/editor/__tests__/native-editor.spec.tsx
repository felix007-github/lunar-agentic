// @ts-nocheck
const assert = require('node:assert/strict');
global.IS_REACT_ACT_ENVIRONMENT = true;
global.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {
    this.disconnected = true;
  }
};
const rectangle = () => ({
  x: 0,
  y: 0,
  top: 0,
  bottom: 0,
  left: 0,
  right: 0,
  width: 0,
  height: 0,
  toJSON() {
    return {};
  },
});
Range.prototype.getBoundingClientRect = rectangle;
Range.prototype.getClientRects = () =>
  Object.assign([], {
    item() {
      return null;
    },
  });
HTMLElement.prototype.scrollIntoView = function () {};
HTMLElement.prototype.scrollTo = function ({ top = 0, left = 0 }) {
  this.scrollTop = top;
  this.scrollLeft = left;
};
const React = require('react');
const { act } = React;
const { createRoot } = require('react-dom/client');
const { HtmlEditor } = require('../components');
const { formatter } = require('@mache-hangar/lunar-editor-core/code/formatter');

async function mount(props) {
  const container = document.createElement('div');
  document.body.append(container);
  const root = createRoot(container);
  const ref = React.createRef();
  const render = async (next) => {
    await act(async () =>
      root.render(
        React.createElement(
          React.StrictMode,
          null,
          React.createElement(HtmlEditor, { ...next, ref })
        )
      )
    );
  };
  await render(props);
  return {
    container,
    ref,
    render,
    async close() {
      await act(async () => root.unmount());
      container.remove();
    },
  };
}

test('cancels a pending Raw preparation when a different document arrives', async () => {
  const fixture = await mount({ content: '<p>Document A</p>' });
  try {
    let switching;
    await act(async () => {
      switching = fixture.ref.current.setEditorMode('raw');
    });
    await fixture.render({ content: '<p>Document B</p>' });
    await act(async () => assert.equal(await switching, false));
    assert.ok(
      fixture.container.querySelector(
        '.html-editor__lunar.html-editor__pane--active'
      )
    );
    assert.equal(
      fixture.container.querySelector('.html-editor__loading'),
      null
    );
    assert.match(await fixture.ref.current.getHtml(), /Document B/);
  } finally {
    await fixture.close();
  }
});

test('does not commit an old Raw read into a newly loaded document', async () => {
  const fixture = await mount({ content: '<p>Document A</p>' });
  try {
    const api = fixture.ref.current;
    await act(async () => api.setEditorMode('raw'));
    const code = api.codeEditorEl;
    const original = code.getValue;
    let finish;
    code.getValue = () =>
      new Promise((resolve) => {
        finish = resolve;
      });
    const reading = api.getHtml();
    await fixture.render({ content: '<p>Document B</p>' });
    code.getValue = original;
    let html;
    await act(async () => {
      finish('<p>Old Raw result</p>');
      html = await reading;
    });
    assert.match(html, /Document B/);
    assert.doesNotMatch(html, /Old Raw result/);
    assert.equal((await api.getSourceHistoryState()).canUndo, false);
  } finally {
    await fixture.close();
  }
});

test('mounts native React engines once through StrictMode and cleans them on unmount', async () => {
  const events = [];
  const fixture = await mount({
    content: '<p>Alpha</p>',
    onSourceStateChange: (detail) => events.push(detail),
  });
  const api = fixture.ref.current;
  const observer = api.codeEditorEl.resizeObserver;
  assert.equal(fixture.container.querySelectorAll('.ProseMirror').length, 1);
  assert.equal(fixture.container.querySelectorAll('.cm-editor').length, 1);
  assert.equal(
    fixture.container.querySelectorAll(
      'wt-html-editor, wt-lunar-editor, wt-code-editor'
    ).length,
    0
  );
  assert.equal(events.at(-1).status, 'synchronized');
  assert.equal(events.at(-1) instanceof CustomEvent, false);
  assert.match(await api.getHtml(), /<p>Alpha<\/p>/);
  await fixture.close();
  assert.equal(api.richEditorEl, undefined);
  assert.equal(observer.disconnected, true);
});

test('keeps the PM view and history through unrelated React rerenders and uses current callbacks', async () => {
  const first = [],
    second = [];
  const fixture = await mount({
    content: '<p>Alpha</p>',
    onHistoryStateChange: (value) => first.push(value),
  });
  try {
    const api = fixture.ref.current;
    const view = api.richEditorEl.view;
    await act(async () => view.dispatch(view.state.tr.insertText('!', 6)));
    assert.match(await api.getHtml(), /Alpha!/);
    await fixture.render({
      content: '<p>Alpha</p>',
      showSectionTags: false,
      onHistoryStateChange: (value) => second.push(value),
    });
    assert.equal(api.richEditorEl.view, view);
    await act(async () => assert.equal(await api.undo(), true));
    assert.match(await api.getHtml(), /<p>Alpha<\/p>/);
    assert.equal(second.at(-1).canRedo, true);
    await act(async () => assert.equal(await api.redo(), true));
    assert.match(await api.getHtml(), /Alpha!/);
  } finally {
    await fixture.close();
  }
});

test('resets source generation and editing history when the document prop changes', async () => {
  const fixture = await mount({ content: '<p>Document A</p>' });
  try {
    const api = fixture.ref.current;
    const view = api.richEditorEl.view;
    const before = (await api.getSourceState()).sourceVersion.generation;
    await act(async () => view.dispatch(view.state.tr.insertText('!', 2)));
    await fixture.render({ content: '<p>Document B</p>' });
    assert.equal(api.richEditorEl.view, view);
    assert.match(await api.getHtml(), /Document B/);
    assert.ok((await api.getSourceState()).sourceVersion.generation > before);
    assert.deepEqual(await api.getHistoryState(), {
      canUndo: false,
      canRedo: false,
    });
  } finally {
    await fixture.close();
  }
});

test('switches Rich, Raw and Preview without losing source or cross-mode history', async () => {
  // Raw mode presents formatted HTML. Start from that representation so the
  // assertion isolates mode synchronization rather than formatter changes.
  const content = await formatter.formatXml(
    "<!DOCTYPE html><html><body><!--keep--><p id='line'>Alpha&nbsp;Beta</p></body></html>"
  );
  const fixture = await mount({ content });
  try {
    const api = fixture.ref.current;
    const before = await api.getHtml();
    await act(async () => assert.equal(await api.setEditorMode('raw'), true));
    assert.ok(
      fixture.container.querySelector(
        '.html-editor__code.html-editor__pane--active'
      )
    );
    assert.equal(await api.getHtml(), before);
    await act(async () =>
      assert.equal(await api.setEditorMode('preview'), true)
    );
    assert.match(
      fixture.container.querySelector('.html-preview__document').textContent,
      /Alpha/
    );
    await act(async () => assert.equal(await api.setEditorMode('rich'), true));
    assert.equal(await api.getHtml(), before);
    await act(async () => assert.equal(await api.setEditorMode('raw'), true));
    const code = api.codeEditorEl.editor.codeEditor;
    await act(async () =>
      code.dispatch({
        changes: {
          from: 0,
          to: code.state.doc.length,
          insert: '<html><body><p>Changed</p></body></html>',
        },
      })
    );
    await act(async () => assert.equal(await api.setEditorMode('rich'), true));
    assert.match(await api.getHtml(), /<p>Changed<\/p>/);
    assert.equal((await api.getSourceHistoryState()).canUndo, true);
    await act(async () => assert.equal(await api.undoSourceCheckpoint(), true));
    assert.equal(await api.getHtml(), before);
    await act(async () => assert.equal(await api.redoSourceCheckpoint(), true));
    assert.match(await api.getHtml(), /<p>Changed<\/p>/);
  } finally {
    await fixture.close();
  }
});
