// @ts-nocheck
import {
  closeHistory,
  history,
  redo,
  undo,
  EditorState,
} from '@mache-hangar/lunar-editor-core/pm';
import { getLunarReviewRanges } from '../../plugins/decorations/index';
import { createLunarReviewActionTransaction } from '../../plugins/review/index';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  exportLunarSourceCommit,
  exportLunarSourceHtml,
  getLunarSourceState,
  LunarSourceExportError,
} from '../../runtime/source/index';

function createState(html: string, sourceGeneration = 0, sourceRevision = 0) {
  const projection = projectLunarHtml(html, sourceRevision);
  return EditorState.create({
    doc: projection.doc,
    plugins: [
      createLunarSourceMapPlugin({
        document: projection.sourceDocument,
        sourceMap: projection.sourceMap,
        sourceGeneration,
      }),
      history(),
    ],
  });
}

function applyCompiled(state: EditorState, transaction) {
  return state.apply(compileLunarSourceTransaction(state, transaction));
}

function runHistoryCommand(state: EditorState, command: typeof undo) {
  let nextState: EditorState | undefined;
  expect(
    command(state, (transaction) => {
      nextState = state.apply(
        compileLunarSourceTransaction(state, transaction)
      );
    })
  ).toBe(true);
  return nextState!;
}

describe('Lunar source export', () => {
  it('returns untouched HTML byte-for-byte from the SourceDocument', () => {
    const html =
      "<!--head--><p data-x = '1'>A&nbsp;B</p>\n<custom z='1'>Keep&nbsp;Me</custom>";

    expect(exportLunarSourceHtml(createState(html))).toBe(html);
  });

  it('exports the Rich projection with its authority generation and shared revision', () => {
    const state = createState('<p>Alpha</p>', 7, 11);

    expect(exportLunarSourceCommit(state)).toMatchObject({
      html: '<p>Alpha</p>',
      sourceVersion: { generation: 7, revision: 11 },
    });
  });

  it('omits editor-only navigation nodes without serializing untouched HTML', () => {
    const html =
      "<!-- page_number: 2 --><div class='html-page-section html-page-marker' data-page-number='2'>Page 2</div>\n<p data-x = '1'>A&nbsp;B</p><span data-html-editor-artifact='review-actions-anchor'>UI</span>";

    expect(exportLunarSourceHtml(createState(html))).toBe(
      "<!-- page_number: 2 -->\n<p data-x = '1'>A&nbsp;B</p>"
    );
  });

  it('exports ordinary Rich edits without normalizing untouched siblings', () => {
    const html = "<p data-x = '1'>Alpha</p><custom z='1'>Keep&nbsp;Me</custom>";
    let state = createState(html);
    const span = getLunarSourceState(state)!.sourceMap.textSpans.find(
      (candidate) => candidate.exact
    )!;

    state = applyCompiled(state, state.tr.insertText('X', span.pmTo));

    expect(exportLunarSourceHtml(state)).toBe(
      '<p data-x="1">AlphaX</p><custom z=\'1\'>Keep&nbsp;Me</custom>'
    );
  });

  it('exports review resolution directly from source mutations', () => {
    const html =
      "<add class='review-change--block'><p id='new'>New</p></add><p>Keep</p>";
    let state = createState(html);
    const range = getLunarReviewRanges(state.doc)[0];
    const transaction = createLunarReviewActionTransaction(
      state,
      { ...range, action: 'accept' },
      { action: 'accept', operationId: 'review-export', tag: 'add' }
    )!;

    state = applyCompiled(state, transaction);

    expect(exportLunarSourceHtml(state)).toBe("<p id='new'>New</p><p>Keep</p>");
  });

  it('follows the same source history through Undo and Redo', () => {
    const html = '<p>Alpha</p><p>Keep</p>';
    let state = createState(html);
    const span = getLunarSourceState(state)!.sourceMap.textSpans.find(
      (candidate) => candidate.exact
    )!;
    state = applyCompiled(
      state,
      closeHistory(state.tr.insertText('X', span.pmTo))
    );
    expect(exportLunarSourceHtml(state)).toBe('<p>AlphaX</p><p>Keep</p>');

    state = runHistoryCommand(state, undo);
    expect(exportLunarSourceHtml(state)).toBe(html);

    state = runHistoryCommand(state, redo);
    expect(exportLunarSourceHtml(state)).toBe('<p>AlphaX</p><p>Keep</p>');
  });

  it('rejects export when a Rich transaction is not represented in source state', () => {
    let state = createState('<p>Alpha</p>');
    state = state.apply(state.tr.insertText('X', 2));

    expect(() => exportLunarSourceHtml(state)).toThrow(LunarSourceExportError);
    try {
      exportLunarSourceHtml(state);
    } catch (error) {
      expect(error).toMatchObject({
        code: 'source-state-not-synchronized',
        status: 'untracked',
      });
    }
  });

  it('recovers synchronized export after Undo returns to the source projection', () => {
    const html = '<p>Alpha</p>';
    let state = createState(html);
    state = state.apply(closeHistory(state.tr.insertText('X', 2)));

    expect(getLunarSourceState(state)?.status).toBe('untracked');
    expect(() => exportLunarSourceHtml(state)).toThrow(LunarSourceExportError);

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceState(state)).toMatchObject({
      status: 'synchronized',
      diagnostics: [],
    });
    expect(exportLunarSourceHtml(state)).toBe(html);

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceState(state)).toMatchObject({
      status: 'synchronized',
      diagnostics: [],
    });
    expect(exportLunarSourceHtml(state)).toBe('<p>AXlpha</p>');
  });

  it('rejects export when no source plugin state exists', () => {
    expect(() => exportLunarSourceHtml(undefined)).toThrow(
      LunarSourceExportError
    );
    try {
      exportLunarSourceHtml(undefined);
    } catch (error) {
      expect(error).toMatchObject({ code: 'source-state-unavailable' });
    }
  });
});
