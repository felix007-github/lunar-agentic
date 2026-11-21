// @ts-nocheck
jest.mock('@mache-hangar/lunar-editor-core/code/formatter', () => ({
  formatter: {
    formatXml: jest
      .fn()
      .mockResolvedValue(
        '<html>\n  <body>\n    <p>Keep</p>\n  </body>\n</html>\n'
      ),
  },
}));

import { LunarSourceExportError } from '../../runtime/source/index';
import { HtmlEditorController } from '../../runtime/controllers/html-editor-controller';

describe('HtmlEditorController source export handling', () => {
  it('delegates toolbar undo/redo to rich editing history, not source checkpoints', async () => {
    const editor = new HtmlEditorController() as any;
    editor.richEditorEl = {
      getHistoryState: jest
        .fn()
        .mockResolvedValue({ canUndo: true, canRedo: false }),
      undo: jest.fn().mockResolvedValue(true),
      redo: jest.fn().mockResolvedValue(false),
    };
    await expect(editor.getHistoryState()).resolves.toEqual({
      canUndo: true,
      canRedo: false,
    });
    await expect(editor.undo()).resolves.toBe(true);
    await expect(editor.redo()).resolves.toBe(false);
    expect(editor.richEditorEl.undo).toHaveBeenCalledTimes(1);
    expect(editor.richEditorEl.redo).toHaveBeenCalledTimes(1);
    editor.editorMode = 'raw';
    await expect(editor.getHistoryState()).resolves.toEqual({
      canUndo: false,
      canRedo: false,
    });
    await expect(editor.undo()).resolves.toBe(false);
    await expect(editor.redo()).resolves.toBe(false);
    expect(editor.richEditorEl.undo).toHaveBeenCalledTimes(1);
    expect(editor.richEditorEl.redo).toHaveBeenCalledTimes(1);
  });

  it('delegates top-toolbar formatting only while Rich mode is active', async () => {
    const formatting = {
      available: true,
      tags: {
        b: 'active',
        i: 'inactive',
        u: 'inactive',
        s: 'inactive',
        sup: 'inactive',
        sub: 'inactive',
      },
    };
    const editor = new HtmlEditorController() as any;
    editor.editorMode = 'rich';
    editor.richEditorEl = {
      getSelectionFormattingState: jest.fn().mockResolvedValue(formatting),
      toggleInlineFormatting: jest.fn().mockResolvedValue(true),
    };

    await expect(editor.getSelectionFormattingState()).resolves.toBe(
      formatting
    );
    await expect(editor.toggleInlineFormatting('b')).resolves.toBe(true);
    expect(editor.richEditorEl.toggleInlineFormatting).toHaveBeenCalledWith(
      'b'
    );

    editor.editorMode = 'preview';
    await expect(editor.toggleInlineFormatting('i')).resolves.toBe(false);
    await expect(editor.getSelectionFormattingState()).resolves.toMatchObject({
      available: false,
    });
    expect(editor.richEditorEl.toggleInlineFormatting).toHaveBeenCalledTimes(1);
  });

  it('keeps zero-edit Code/Rich switches on the same source revision', async () => {
    const original =
      "<html><head><title>A&nbsp;Title</title></head><body><p data-x = '1'>Keep</p></body></html>";
    const editor = new HtmlEditorController() as any;
    editor.resetContent(original);
    editor.waitForNextFrame = jest.fn().mockResolvedValue(undefined);
    const version = editor.session.getRichSourceVersion();
    editor.richEditorEl = {
      getSourceCommit: jest.fn().mockResolvedValue({
        html: "<p data-x = '1'>Keep</p>",
        sourceVersion: version,
      }),
      isChanged: jest.fn().mockResolvedValue(false),
      getCurrentRevealTarget: jest.fn().mockResolvedValue({}),
    };
    let codeValue = original;
    let cleanValue = original;
    editor.codeEditorEl = {
      getValue: jest.fn(async () => codeValue),
      setValue: jest.fn(async value => { codeValue = value; }),
      markClean: jest.fn(async () => { cleanValue = codeValue; }),
      resetHistory: jest.fn().mockResolvedValue(undefined),
      layout: jest.fn().mockResolvedValue(undefined),
      revealTarget: jest.fn().mockResolvedValue(true),
      getUserSelectionVersion: jest.fn().mockResolvedValue(0),
      isChanged: jest.fn(async () => codeValue !== cleanValue),
    };

    await expect(editor.setEditorMode('raw')).resolves.toBe(true);
    expect(editor.codeEditorHtml).toBe(original);
    expect(editor.codeEditorEl.setValue).toHaveBeenCalledWith(
      '<html>\n  <body>\n    <p>Keep</p>\n  </body>\n</html>\n'
    );
    expect(
      editor.codeEditorEl.setValue.mock.invocationCallOrder[0]
    ).toBeLessThan(
      editor.codeEditorEl.revealTarget.mock.invocationCallOrder[0]
    );
    expect(editor.session.getState().sourceRevision).toBe(0);

    await expect(editor.setEditorMode('rich')).resolves.toBe(true);
    expect(editor.session.getState().sourceRevision).toBe(0);
  });

  it('commits manual Code formatting as a source checkpoint', async () => {
    const original = '<html><body><p>Keep</p></body></html>';
    const editor = new HtmlEditorController() as any;
    editor.resetContent(original);
    editor.sourceCheckpointChange = { emit: jest.fn() };
    editor.codeEditorEl = {
      getCurrentRevealTarget: jest
        .fn()
        .mockResolvedValue({ targetText: 'Keep' }),
      getValue: jest.fn().mockResolvedValue(original),
      setValue: jest.fn().mockResolvedValue(undefined),
      markClean: jest.fn().mockResolvedValue(undefined),
      resetHistory: jest.fn().mockResolvedValue(undefined),
      layout: jest.fn().mockResolvedValue(undefined),
      revealTarget: jest.fn().mockResolvedValue(true),
    };

    await editor.formatCodeEditor();

    const formatted = editor.codeEditorEl.setValue.mock.calls[0][0];
    expect(formatted).toContain('\n  <body>');
    expect(editor.codeEditorEl.revealTarget).toHaveBeenCalledWith({
      targetText: 'Keep',
    });
    expect(editor.session.getState()).toMatchObject({
      documentHtml: formatted,
      sourceRevision: 1,
    });
    expect(editor.sourceCheckpointChange.emit).toHaveBeenCalledWith(
      expect.objectContaining({
        action: 'create',
        checkpoint: expect.objectContaining({ origin: 'code' }),
      })
    );
  });

  it('commits a Code edit before rebuilding the Rich projection', async () => {
    const original = '<html><body><p>Original</p></body></html>';
    const edited = '<html><body><p>Edited</p></body></html>';
    const editor = new HtmlEditorController() as any;
    editor.resetContent(original);
    editor.editorMode = 'raw';
    editor.sourceCheckpointChange = { emit: jest.fn() };
    let appliedRichHtml = editor.richEditorHtml;
    let appliedRichVersion = editor.richSourceVersion;
    let modeWhenRichSourceWasApplied;
    editor.richEditorEl = {
      setSourceInput: jest
        .fn()
        .mockImplementation(async (html, sourceVersion) => {
          modeWhenRichSourceWasApplied = editor.editorMode;
          appliedRichHtml = html;
          appliedRichVersion = sourceVersion;
        }),
      getSourceCommit: jest.fn().mockImplementation(async () => ({
        html: appliedRichHtml,
        sourceVersion: appliedRichVersion,
      })),
    };
    editor.codeEditorEl = {
      isChanged: jest.fn().mockResolvedValue(true),
      getCurrentRevealTarget: jest
        .fn()
        .mockResolvedValue({ targetText: 'Edited' }),
      getValue: jest.fn().mockResolvedValue(edited),
      markClean: jest.fn().mockResolvedValue(undefined),
      resetHistory: jest.fn().mockResolvedValue(undefined),
    };

    await expect(editor.setEditorMode('rich')).resolves.toBe(true);

    expect(editor.session.getState()).toMatchObject({
      documentHtml: edited,
      sourceRevision: 1,
    });
    expect(editor.codeEditorHtml).toBe(edited);
    expect(editor.richEditorHtml).toContain('<p>Edited</p>');
    expect(editor.richEditorEl.setSourceInput).toHaveBeenCalledWith(
      '<p>Edited</p>',
      editor.session.getRichSourceVersion()
    );
    expect(modeWhenRichSourceWasApplied).toBe('raw');
    await expect(editor.getHtml()).resolves.toBe(edited);
    expect(editor.codeEditorEl.resetHistory).toHaveBeenCalledTimes(1);
    expect(editor.sourceCheckpointChange.emit).toHaveBeenCalledWith({
      action: 'create',
      checkpoint: expect.objectContaining({ id: 'code-checkpoint-1' }),
      history: expect.objectContaining({ canUndo: true, canRedo: false }),
    });
  });

  it('commits and publishes a Code checkpoint when getHtml saves Code mode', async () => {
    const original = '<html><body><p>Original</p></body></html>';
    const edited = '<html><body><p>Saved in Code</p></body></html>';
    const editor = new HtmlEditorController() as any;
    editor.resetContent(original);
    editor.editorMode = 'raw';
    editor.sourceCheckpointChange = { emit: jest.fn() };
    editor.codeEditorEl = {
      getValue: jest.fn().mockResolvedValue(edited),
      markClean: jest.fn().mockResolvedValue(undefined),
      resetHistory: jest.fn().mockResolvedValue(undefined),
    };

    await expect(editor.getHtml()).resolves.toBe(edited);

    expect(editor.richEditorHtml).toContain('<p>Saved in Code</p>');
    expect(editor.codeEditorEl.resetHistory).toHaveBeenCalledTimes(1);
    expect(editor.sourceCheckpointChange.emit).toHaveBeenCalledWith(
      expect.objectContaining({
        action: 'create',
        checkpoint: expect.objectContaining({ id: 'code-checkpoint-1' }),
      })
    );
  });

  it('undoes and redoes a committed Code checkpoint from Rich mode', async () => {
    const original = '<html><body><p>Original</p></body></html>';
    const edited = '<html><body><p>Edited</p></body></html>';
    const editor = new HtmlEditorController() as any;
    editor.resetContent(original);
    editor.session.enterRichEditor(edited);
    editor.richEditorHtml = editor.session.getState().editorHtml;
    editor.sourceCheckpointChange = { emit: jest.fn() };
    const richHtml = ['<p>Edited</p>', '<p>Original</p>'];
    editor.richEditorEl = {
      getSourceCommit: jest.fn().mockImplementation(async () => ({
        html: richHtml.shift(),
        sourceVersion: editor.session.getRichSourceVersion(),
      })),
      setSourceInput: jest.fn().mockResolvedValue(undefined),
    };

    await expect(editor.undoSourceCheckpoint()).resolves.toBe(true);
    expect(editor.session.getState().documentHtml).toBe(original);
    expect(editor.richEditorEl.setSourceInput).toHaveBeenLastCalledWith(
      '<p>Original</p>',
      editor.session.getRichSourceVersion()
    );

    await expect(editor.redoSourceCheckpoint()).resolves.toBe(true);
    expect(editor.session.getState().documentHtml).toBe(edited);
    expect(editor.richEditorEl.setSourceInput).toHaveBeenLastCalledWith(
      '<p>Edited</p>',
      editor.session.getRichSourceVersion()
    );
    expect(
      editor.sourceCheckpointChange.emit.mock.calls.map(
        ([detail]) => detail.action
      )
    ).toEqual(['undo', 'redo']);
  });

  it('hands an unhandled history shortcut to source checkpoints', () => {
    const editor = new HtmlEditorController() as any;
    editor.resetContent('<p>Original</p>');
    editor.session.enterRichEditor('<p>Edited</p>');
    editor.applySourceCheckpoint = jest.fn().mockResolvedValue(true);
    const event = {
      altKey: false,
      ctrlKey: true,
      metaKey: false,
      shiftKey: false,
      key: 'z',
      defaultPrevented: false,
      preventDefault: jest.fn(),
    };

    editor.handleSessionHistoryKeyDown(event);

    expect(event.preventDefault).toHaveBeenCalledTimes(1);
    expect(editor.applySourceCheckpoint).toHaveBeenCalledWith('undo');
  });

  it('propagates Rich source export failures to getHtml callers', async () => {
    const failure = new LunarSourceExportError(
      'source-state-not-synchronized',
      'Source state is untracked.',
      'untracked'
    );
    const editor = new HtmlEditorController() as any;
    editor.editorMode = 'rich';
    editor.sourceExportError = { emit: jest.fn() };
    editor.richEditorEl = {
      getSourceCommit: jest.fn().mockRejectedValue(failure),
    };

    await expect(editor.getHtml()).rejects.toBe(failure);
    expect(editor.sourceExportError.emit).toHaveBeenCalledTimes(1);
  });

  it('returns to Rich mode when Rich-to-Code source export fails', async () => {
    const failure = new LunarSourceExportError(
      'source-state-not-synchronized',
      'Source state is conflicted.',
      'conflict'
    );
    const editor = new HtmlEditorController() as any;
    editor.editorMode = 'rich';
    editor.codeRenderVersion = 2;
    editor.pendingCodeRevealTarget = { targetId: 'target' };
    editor.sourceExportError = { emit: jest.fn() };
    editor.prepareCodeEditor = jest.fn().mockRejectedValue(failure);
    editor.restorePendingRichScrollPosition = jest
      .fn()
      .mockResolvedValue(undefined);
    const consoleError = jest
      .spyOn(console, 'error')
      .mockImplementation(() => undefined);

    try {
      await expect(editor.setEditorMode('raw')).resolves.toBe(false);

      expect(editor.editorMode).toBe('rich');
      expect(editor.codeEditorBusy).toBe(false);
      expect(editor.pendingCodeRevealTarget).toEqual({});
      expect(editor.restorePendingRichScrollPosition).toHaveBeenCalledTimes(1);
      expect(editor.sourceExportError.emit).toHaveBeenCalledTimes(1);
      expect(consoleError).toHaveBeenCalledWith(
        '[HtmlEditorController] Failed to prepare Code mode from synchronized Rich source.',
        failure
      );
    } finally {
      consoleError.mockRestore();
    }
  });

  it('validates Rich source before Code mode even when Rich is marked clean', async () => {
    const editor = new HtmlEditorController() as any;
    editor.resetContent('<p>Synced</p>');
    editor.codeRenderVersion = 4;
    editor.hasCodeSnapshot = true;
    editor.waitForNextFrame = jest.fn().mockResolvedValue(undefined);
    editor.richEditorEl = {
      getSourceCommit: jest.fn().mockResolvedValue({
        html: '<p>Synced</p>',
        sourceVersion: editor.session.getRichSourceVersion(),
      }),
      isChanged: jest.fn().mockResolvedValue(false),
    };

    await editor.prepareCodeEditor(4);

    expect(editor.richEditorEl.getSourceCommit).toHaveBeenCalledTimes(1);
    expect(editor.codeEditorBusy).toBe(false);
  });

  it('exposes source status and clears the issue after synchronization recovers', () => {
    const editor = new HtmlEditorController() as any;
    editor.sourceExportError = { emit: jest.fn() };
    editor.sourceStateChange = { emit: jest.fn() };
    const untrackedEvent = {
      detail: {
        status: 'untracked',
        sourceRevision: 0,
        mapRevision: 1,
        diagnostics: [
          { code: 'unsupported', message: 'Unsupported Rich edit.' },
        ],
      },
      stopPropagation: jest.fn(),
    };

    editor.handleSourceStateChange(untrackedEvent.detail);
    expect(editor.sourceIssue).toMatchObject({
      status: 'untracked',
      message: 'Unsupported Rich edit.',
    });
    expect(editor.sourceExportError.emit).not.toHaveBeenCalled();

    editor.handleSourceStateChange({
      status: 'synchronized',
      sourceRevision: 0,
      mapRevision: 2,
      diagnostics: [],
    });
    expect(editor.sourceIssue).toBeUndefined();
    expect(editor.sourceStateChange.emit).toHaveBeenCalledTimes(2);
  });

  it('adopts a versioned Rich commit at the source authority boundary', async () => {
    const editor = new HtmlEditorController() as any;
    editor.resetContent('<html><body><p>Original</p></body></html>');
    editor.sourceStateChange = { emit: jest.fn() };
    const version = editor.session.getRichSourceVersion();
    editor.richEditorEl = {
      getSourceCommit: jest.fn().mockResolvedValue({
        html: '<p>Edited</p>',
        sourceVersion: { ...version, revision: version.revision + 1 },
      }),
    };

    await expect(editor.getHtml()).resolves.toBe(
      '<html><body><p>Edited</p></body></html>'
    );

    expect(editor.session.getState()).toMatchObject({
      documentHtml: '<html><body><p>Edited</p></body></html>',
      sourceRevision: version.revision + 1,
    });
  });

  it('restores the synchronized source into the host HTML session', async () => {
    const editor = new HtmlEditorController() as any;
    editor.resetContent('<html><body><p>Original</p></body></html>');
    editor.sourceIssue = {
      code: 'source-state-not-synchronized',
      message: 'Conflict.',
    };
    editor.hasCodeSnapshot = true;
    const version = editor.session.getRichSourceVersion();
    const restoredVersion = { ...version, revision: version.revision + 1 };
    editor.richEditorEl = {
      getSourceState: jest.fn().mockResolvedValue({
        html: '<p>Synced</p>',
        sourceVersion: restoredVersion,
        sourceRevision: restoredVersion.revision,
      }),
      getSourceCommit: jest.fn().mockResolvedValue({
        html: '<p>Synced</p>',
        sourceVersion: restoredVersion,
      }),
      restoreLastSynchronizedSource: jest.fn().mockResolvedValue(true),
    };

    await expect(editor.restoreLastSynchronizedSource()).resolves.toBe(true);

    expect(editor.richEditorHtml).toContain('<p>Synced</p>');
    expect(editor.codeEditorHtml).toContain('<p>Synced</p>');
    expect(editor.hasCodeSnapshot).toBe(false);
    expect(editor.sourceIssue).toBeUndefined();
  });

  it('delegates the AI preview lifecycle to the Rich editor', async () => {
    const editor = new HtmlEditorController() as any;
    const context = {
      ok: true,
      value: {
        baseVersion: { generation: 1, revision: 2 },
        context: { selection: { kind: 'none' } },
      },
    };
    const preview = {
      kind: 'previewed',
      preview: { proposalId: 'proposal-1' },
    };
    const accepted = {
      kind: 'accepted',
      proposalId: 'proposal-1',
      sourceOperationId: 'source-operation-1',
    };
    const retrievalCatalog = {
      ok: true,
      value: {
        baseVersion: { generation: 1, revision: 2 },
        totalCandidateCount: 1,
        totalCandidateCharacters: 5,
        chunks: [],
      },
    };
    editor.editorMode = 'rich';
    editor.richEditorEl = {
      getAiContext: jest.fn().mockResolvedValue(context),
      getAiRetrievalCatalog: jest.fn().mockResolvedValue(retrievalCatalog),
      holdAiSelection: jest.fn().mockResolvedValue(true),
      releaseAiSelection: jest.fn().mockResolvedValue(true),
      previewAiEditProposal: jest.fn().mockResolvedValue(preview),
      getAiEditPreview: jest.fn().mockResolvedValue({
        preview: preview.preview,
        stale: false,
      }),
      revealAiEditPreviewChange: jest.fn().mockResolvedValue(true),
      revealAiEditNode: jest.fn().mockResolvedValue(true),
      acceptAiEditPreview: jest.fn().mockResolvedValue(accepted),
      rejectAiEditPreview: jest.fn().mockResolvedValue({
        kind: 'discarded',
        proposalId: 'proposal-1',
      }),
    };

    await expect(editor.getAiContext({ includeOutline: false })).resolves.toBe(
      context
    );
    await expect(editor.getAiRetrievalCatalog()).resolves.toBe(
      retrievalCatalog
    );
    await expect(editor.holdAiSelection()).resolves.toBe(true);
    await expect(editor.releaseAiSelection()).resolves.toBe(true);
    await expect(
      editor.previewAiEditProposal({ proposalId: 'proposal-1' }, 'request-1')
    ).resolves.toBe(preview);
    await expect(editor.getAiEditPreview()).resolves.toEqual({
      preview: preview.preview,
      stale: false,
    });
    await expect(editor.revealAiEditPreviewChange('operation-1')).resolves.toBe(
      true
    );
    expect(editor.richEditorEl.revealAiEditPreviewChange).toHaveBeenCalledWith(
      'operation-1'
    );
    await expect(editor.acceptAiEditPreview()).resolves.toBe(accepted);
    const nodeReference = { version: 1, path: [0], label: 'Target' };
    await expect(editor.revealAiEditNode(nodeReference)).resolves.toBe(true);
    expect(editor.richEditorEl.revealAiEditNode).toHaveBeenCalledWith(
      nodeReference
    );
    await expect(editor.rejectAiEditPreview()).resolves.toMatchObject({
      kind: 'discarded',
    });
  });

  it('rejects AI context and proposal application while Code mode owns edits', async () => {
    const editor = new HtmlEditorController() as any;
    editor.editorMode = 'raw';
    editor.richEditorEl = {
      getAiContext: jest.fn(),
      getAiRetrievalCatalog: jest.fn(),
      holdAiSelection: jest.fn(),
      previewAiEditProposal: jest.fn(),
      revealAiEditPreviewChange: jest.fn(),
      revealAiEditNode: jest.fn(),
      acceptAiEditPreview: jest.fn(),
    };

    await expect(editor.getAiContext()).resolves.toMatchObject({
      ok: false,
      code: 'source-not-synchronized',
    });
    await expect(editor.getAiRetrievalCatalog()).resolves.toMatchObject({
      ok: false,
      code: 'source-not-synchronized',
    });
    await expect(editor.holdAiSelection()).resolves.toBe(false);
    await expect(
      editor.revealAiEditNode({ version: 1, path: [0] })
    ).resolves.toBe(false);
    expect(editor.richEditorEl.revealAiEditNode).not.toHaveBeenCalled();
    await expect(editor.revealAiEditPreviewChange('operation-1')).resolves.toBe(
      false
    );
    await expect(
      editor.previewAiEditProposal({}, 'request-raw')
    ).resolves.toMatchObject({
      kind: 'rejected',
      code: 'source-state-not-synchronized',
      requestId: 'request-raw',
    });
    await expect(editor.acceptAiEditPreview()).resolves.toMatchObject({
      kind: 'rejected',
      code: 'source-state-not-synchronized',
    });
    expect(editor.richEditorEl.getAiContext).not.toHaveBeenCalled();
    expect(editor.richEditorEl.getAiRetrievalCatalog).not.toHaveBeenCalled();
    expect(editor.richEditorEl.holdAiSelection).not.toHaveBeenCalled();
    expect(editor.richEditorEl.previewAiEditProposal).not.toHaveBeenCalled();
    expect(
      editor.richEditorEl.revealAiEditPreviewChange
    ).not.toHaveBeenCalled();
    expect(editor.richEditorEl.acceptAiEditPreview).not.toHaveBeenCalled();
  });
});

describe('HtmlEditorController preview mode', () => {
  it('projects the latest rich editor source into the preview pane', async () => {
    const original = '<html><body><p>Original</p></body></html>';
    const editor = new HtmlEditorController() as any;
    editor.resetContent(original);
    const version = editor.session.getRichSourceVersion();
    editor.richEditorEl = {
      getSourceCommit: jest.fn().mockResolvedValue({
        html: '<p>Updated in rich mode</p>',
        sourceVersion: { ...version, revision: version.revision + 1 },
      }),
    };

    await expect(editor.setEditorMode('preview')).resolves.toBe(true);

    expect(editor.editorMode).toBe('preview');
    expect(editor.previewHtml).toContain('Updated in rich mode');
  });
});
