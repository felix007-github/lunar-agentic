// @ts-nocheck
import { HtmlEditorSession } from '../../runtime/utils/html-session';
import { parseSourceHtml } from '@mache-hangar/lunar-editor-core/source/parser';
import { serializeLunarSourceHtml } from '../../runtime/source';

describe('HtmlEditorSession source authority', () => {
  const original = [
    '<!DOCTYPE html>',
    "<html data-version = '1'>",
    '<head><title>A&nbsp;Title</title></head>',
    '<body>',
    "  <p data-x = '1'>Alpha&nbsp;One</p>",
    "  <custom z='1'>Keep&nbsp;Me</custom>",
    '</body>',
    '</html>',
  ].join('\n');

  function richCommit(
    session: HtmlEditorSession,
    html: string,
    revision = session.getState().sourceRevision
  ) {
    return {
      html,
      sourceVersion: {
        ...session.getRichSourceVersion(),
        revision,
      },
    };
  }

  it('keeps the authoritative document byte-for-byte across a zero-edit switch', async () => {
    const session = new HtmlEditorSession(original);
    const initial = session.getState();

    const code = await session.enterCodeEditor(
      richCommit(
        session,
        serializeLunarSourceHtml(parseSourceHtml(initial.editorHtml))
      )
    );

    expect(code.content).toBe(original);
    expect(session.getState()).toMatchObject({
      documentHtml: original,
      sourceRevision: 0,
    });
    expect(session.getSourceHistoryState()).toMatchObject({
      canUndo: false,
      canRedo: false,
      undoDepth: 0,
      redoDepth: 0,
    });
  });

  it('projects a Rich page marker from data-ps without changing the source', () => {
    const source = '<html><body><p data-ps="4">Keep</p></body></html>';
    const session = new HtmlEditorSession(source);
    const projected = session.getState().editorHtml;
    const exported = serializeLunarSourceHtml(parseSourceHtml(projected));

    expect(projected).toContain('data-page-number="4"');
    expect(session.getCurrentHtmlFromRich(richCommit(session, exported))).toBe(
      source
    );
    expect(session.getState().sourceRevision).toBe(0);
  });

  it('does not project a source page comment without matching data-ps', () => {
    const source = [
      '<html><body>',
      '<div data-type="front_matter">',
      '<!-- page_number: 2 -->',
      '<p data-ps="1">Page one content</p>',
      '</div>',
      '</body></html>',
    ].join('');
    const session = new HtmlEditorSession(source);
    const projected = session.getState().editorHtml;

    expect(projected).toContain('data-page-number="1"');
    expect(projected).not.toContain('data-page-number="2"');
    expect(projected.match(/html-page-section/g)).toHaveLength(2);
  });

  it('does not project any page marker without data-ps', () => {
    const session = new HtmlEditorSession(
      '<html><body><!-- page_number: 2 --><p>Unpaged</p></body></html>'
    );

    expect(session.getState().editorHtml).not.toContain('html-page-section');
  });

  it('parses a Code edit into the authoritative source before projecting Rich', () => {
    const session = new HtmlEditorSession(original);
    const edited = original.replace('Alpha&nbsp;One', 'Beta&nbsp;One');

    const rich = session.enterRichEditor(edited);

    expect(session.getState()).toMatchObject({
      documentHtml: edited,
      sourceRevision: 1,
    });
    expect(rich.content).toContain("<p data-x = '1'>Beta&nbsp;One</p>");
    expect(rich.checkpoint).toMatchObject({
      id: 'code-checkpoint-1',
      origin: 'code',
      beforeRevision: 0,
      afterRevision: 1,
    });
    expect(session.getSourceHistoryState()).toMatchObject({
      canUndo: true,
      canRedo: false,
      undoDepth: 1,
      redoDepth: 0,
    });
    expect(
      session.getCurrentHtmlFromRich(richCommit(session, rich.content))
    ).toBe(edited);
    expect(session.getState().sourceRevision).toBe(1);
  });

  it('undoes and redoes a Code checkpoint as one source-history boundary', () => {
    const session = new HtmlEditorSession(original);
    const edited = original.replace('Alpha&nbsp;One', 'Beta&nbsp;One');
    session.enterRichEditor(edited);

    const undone = session.undoSourceCheckpoint();
    expect(undone).toMatchObject({
      action: 'undo',
      checkpoint: { id: 'code-checkpoint-1' },
      history: { canUndo: false, canRedo: true },
    });
    expect(session.getState()).toMatchObject({
      documentHtml: original,
      sourceRevision: 2,
    });

    const redone = session.redoSourceCheckpoint();
    expect(redone).toMatchObject({
      action: 'redo',
      checkpoint: { id: 'code-checkpoint-1' },
      history: { canUndo: true, canRedo: false },
    });
    expect(session.getState()).toMatchObject({
      documentHtml: edited,
      sourceRevision: 3,
    });
  });

  it('clears checkpoint Redo when a new Code branch is committed', () => {
    const session = new HtmlEditorSession(original);
    const firstEdit = original.replace('Alpha&nbsp;One', 'Beta&nbsp;One');
    const branchEdit = original.replace('Alpha&nbsp;One', 'Branch&nbsp;One');
    session.enterRichEditor(firstEdit);
    session.undoSourceCheckpoint();

    const branch = session.enterRichEditor(branchEdit);

    expect(branch.checkpoint?.id).toBe('code-checkpoint-2');
    expect(session.getSourceHistoryState()).toMatchObject({
      canUndo: true,
      canRedo: false,
      undoDepth: 1,
      redoDepth: 0,
    });
    expect(session.redoSourceCheckpoint()).toBeUndefined();
  });

  it('clears checkpoint Redo when Rich starts a new branch', () => {
    const session = new HtmlEditorSession(original);
    const codeEdit = original.replace('Alpha&nbsp;One', 'Beta&nbsp;One');
    session.enterRichEditor(codeEdit);
    session.undoSourceCheckpoint();
    const richBranch = session
      .getState()
      .editorHtml.replace('Alpha&nbsp;One', 'Rich&nbsp;Branch');

    session.getCurrentHtmlFromRich(
      richCommit(session, richBranch, session.getState().sourceRevision + 1)
    );

    expect(session.getSourceHistoryState()).toMatchObject({
      canUndo: false,
      canRedo: false,
    });
    expect(session.redoSourceCheckpoint()).toBeUndefined();
  });

  it('writes a Rich body edit back without changing the head or untouched siblings', () => {
    const session = new HtmlEditorSession(original);
    const rich = session
      .getState()
      .editorHtml.replace('Alpha&nbsp;One', 'Beta&nbsp;One');

    const edited = session.getCurrentHtmlFromRich(
      richCommit(session, rich, session.getState().sourceRevision + 1)
    );

    expect(edited).toContain('<head><title>A&nbsp;Title</title></head>');
    expect(edited).toContain("<p data-x = '1'>Beta&nbsp;One</p>");
    expect(edited).toContain("<custom z='1'>Keep&nbsp;Me</custom>");
    expect(session.getState().sourceRevision).toBe(1);
  });

  it('accepts an empty Code document as an intentional edit', () => {
    const session = new HtmlEditorSession(original);

    expect(session.enterRichEditor('').content).toBe('');
    expect(session.getState()).toMatchObject({
      documentHtml: '',
      sourceRevision: 1,
    });
  });

  it('keeps parser recovery diagnostics with malformed Code source', () => {
    const session = new HtmlEditorSession('<p>Original</p>');
    const malformed = '<p><div>Recovered</p></div>';

    session.enterRichEditor(malformed);

    expect(session.getState().documentHtml).toBe(malformed);
    expect(session.getSourceDocument().diagnostics.length).toBeGreaterThan(0);
  });

  it('adopts the Rich projection revision without creating a second source revision', () => {
    const session = new HtmlEditorSession(
      '<html><body><p>Original</p></body></html>'
    );
    const nextRevision = session.getState().sourceRevision + 1;

    session.getCurrentHtmlFromRich(
      richCommit(session, '<p>Edited</p>', nextRevision)
    );

    expect(session.getState()).toMatchObject({
      documentHtml: '<html><body><p>Edited</p></body></html>',
      sourceRevision: nextRevision,
      richSourceVersion: { revision: nextRevision },
    });
  });

  it('rejects a Rich commit from an obsolete source generation', () => {
    const session = new HtmlEditorSession(
      '<html><body><p>Original</p></body></html>'
    );
    const obsoleteVersion = session.getRichSourceVersion();
    session.enterRichEditor('<html><body><p>Code branch</p></body></html>');

    expect(() =>
      session.getCurrentHtmlFromRich({
        html: '<p>Stale Rich branch</p>',
        sourceVersion: {
          generation: obsoleteVersion.generation,
          revision: obsoleteVersion.revision + 1,
        },
      })
    ).toThrow('stale');
    expect(session.getState().documentHtml).toContain('Code branch');
  });
});
