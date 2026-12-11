import { HtmlEditorController } from '../../runtime/controllers/html-editor-controller';
import { LunarEditorController } from '../../runtime/controllers/lunar-editor-controller';

describe('document persistence snapshots', () => {
  it('notifies ordinary synchronized rich edits even when the synchronization status does not change', () => {
    const rich = new LunarEditorController();
    const mount = document.createElement('div');
    document.body.append(mount);
    rich.hostEl = mount;
    rich.mountEl = mount;
    rich.content = '<p>Original</p>';
    rich.connect();
    const emit = jest.spyOn(rich.sourceStateChange, 'emit');
    try {
      rich.view!.dispatch(rich.view!.state.tr.insertText('A', 1));
      rich.view!.dispatch(rich.view!.state.tr.insertText('B', 2));
      expect(emit).toHaveBeenCalledTimes(2);
      expect(emit.mock.calls.every(([detail]) => detail.status === 'synchronized')).toBe(true);
    } finally {
      rich.dispose();
      mount.remove();
    }
  });

  function rawEditor() {
    const controller = new HtmlEditorController();
    controller.resetContent('<html><body><p>Original</p></body></html>');
    controller.editorMode = 'raw';
    const code = {
      getValue: jest.fn().mockResolvedValue('<html><body><p>Draft</p></body></html>'),
      isChanged: jest.fn().mockResolvedValue(true),
      markClean: jest.fn(),
      resetHistory: jest.fn(),
    };
    controller.codeEditorEl = code as never;
    return { controller, code };
  }

  it('reads raw drafts without committing a checkpoint or clearing code undo', async () => {
    const { controller, code } = rawEditor();
    const before = controller.session.getState();
    await expect(controller.getHtmlSnapshot()).resolves.toContain('<p>Draft</p>');
    await expect(controller.getHtmlSnapshot()).resolves.toContain('<p>Draft</p>');
    expect(controller.session.getState()).toEqual(before);
    expect(controller.session.getSourceHistoryState().canUndo).toBe(false);
    expect(code.markClean).not.toHaveBeenCalled();
    expect(code.resetHistory).not.toHaveBeenCalled();
    controller.dispose();
  });

  it('keeps display formatting out of unchanged raw snapshots and recognizes undo to clean', async () => {
    const { controller, code } = rawEditor();
    code.isChanged.mockResolvedValue(false);
    code.getValue.mockResolvedValue('<html>\n  <body><p>Original</p></body>\n</html>');
    await expect(controller.getHtmlSnapshot()).resolves.toBe('<html><body><p>Original</p></body></html>');
    expect(code.getValue).not.toHaveBeenCalled();
    code.isChanged.mockResolvedValue(true);
    code.getValue.mockResolvedValue('<p>Actual edit</p>');
    await expect(controller.getHtmlSnapshot()).resolves.toBe('<p>Actual edit</p>');
    code.isChanged.mockResolvedValue(false);
    await expect(controller.getHtmlSnapshot()).resolves.toBe('<html><body><p>Original</p></body></html>');
    controller.dispose();
  });

  it('exports accepted rich source instead of preview DOM and tracks undo back to the original', async () => {
    const controller = new HtmlEditorController();
    controller.resetContent('<html><body><p>Original</p></body></html>');
    const version = controller.session.getRichSourceVersion();
    const rich = {
      getSourceCommit: jest.fn().mockResolvedValue({ html: '<p>Original</p>', sourceVersion: version }),
      getHtml: jest.fn().mockResolvedValue('<p>Unaccepted preview</p>'),
    };
    controller.richEditorEl = rich as never;
    await expect(controller.getHtmlSnapshot()).resolves.toBe('<html><body><p>Original</p></body></html>');
    rich.getSourceCommit.mockResolvedValue({ html: '<p>Accepted edit</p>', sourceVersion: { ...version, revision: 1 } });
    await expect(controller.getHtmlSnapshot()).resolves.toContain('Accepted edit');
    rich.getSourceCommit.mockResolvedValue({ html: '<p>Original</p>', sourceVersion: { ...version, revision: 2 } });
    await expect(controller.getHtmlSnapshot()).resolves.toBe('<html><body><p>Original</p></body></html>');
    expect(rich.getHtml).not.toHaveBeenCalled();
    controller.dispose();
  });

  it('deduplicates snapshot notifications and drops stale reads after document replacement', async () => {
    const { controller, code } = rawEditor();
    const emit = jest.spyOn(controller.contentSnapshotChange, 'emit');
    await controller.publishContentSnapshot();
    await controller.publishContentSnapshot();
    expect(emit).toHaveBeenCalledTimes(1);
    let release!: (value: string) => void;
    code.getValue.mockImplementationOnce(() => new Promise<string>(resolve => { release = resolve; }));
    const pending = controller.publishContentSnapshot();
    await Promise.resolve();
    controller.resetContent('<p>Different document</p>');
    release('<p>Stale draft</p>');
    await pending;
    expect(emit).toHaveBeenCalledTimes(1);
    controller.dispose();
  });

  it('publishes recovery even when synchronization returns to the same HTML', async () => {
    const { controller } = rawEditor();
    const emit = jest.spyOn(controller.contentSnapshotChange, 'emit');
    await controller.publishContentSnapshot();
    controller.reportSourceExportError({ code: 'source-state-not-synchronized', message: 'Untracked source', status: 'untracked', diagnostics: [] });
    await controller.publishContentSnapshot();
    expect(emit).toHaveBeenCalledTimes(2);
    expect(emit.mock.calls[0]).toEqual(emit.mock.calls[1]);
    controller.dispose();
  });
});
