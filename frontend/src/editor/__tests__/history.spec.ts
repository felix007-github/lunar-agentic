// @ts-nocheck
jest.mock('mathlive', () => ({ MathfieldElement: class {} }), {
  virtual: true,
});

import { TextSelection } from '@mache-hangar/lunar-editor-core/pm';
import { createLunarEditor } from '../runtime/lunar-editor';
import {
  getLunarHistoryState,
  runLunarHistoryCommand,
} from '@mache-hangar/lunar-editor-core/history';
import { toggleLunarInlineFormatting } from '@mache-hangar/lunar-editor-core/selection/selection-formatting';
import { getLunarSourceSnapshot } from '../runtime/source/index';
import { LunarEditorController as WtLunarEditor } from '../runtime/controllers/lunar-editor-controller';

describe('editor history commands', () => {
  it('shares input and formatting history with synchronized source and clears redo after new input', () => {
    const mount = document.createElement('div');
    document.body.append(mount);
    const onHistoryStateChange = jest.fn();
    const view = createLunarEditor(mount, {
      html: '<p>Alpha</p>',
      editable: () => true,
      editorClass: () => '',
      onDocChanged: () => {},
      onHistoryStateChange,
    });
    // The mock DOM has no native selection geometry; browser checks cover focus/scroll.
    view.scrollToSelection = jest.fn();
    try {
      expect(getLunarHistoryState(view.state)).toEqual({
        canUndo: false,
        canRedo: false,
      });
      expect(runLunarHistoryCommand(view, 'undo')).toBe(false);
      view.dispatch(view.state.tr.insertText('!', 6));
      expect(onHistoryStateChange).toHaveBeenLastCalledWith({
        canUndo: true,
        canRedo: false,
      });
      expect(runLunarHistoryCommand(view, 'undo')).toBe(true);
      expect(getLunarSourceSnapshot(view.state)).toMatchObject({
        status: 'synchronized',
        html: '<p>Alpha</p>',
      });
      expect(onHistoryStateChange).toHaveBeenLastCalledWith({
        canUndo: false,
        canRedo: true,
      });
      expect(runLunarHistoryCommand(view, 'redo')).toBe(true);
      expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>Alpha!</p>');

      view.dispatch(
        view.state.tr.setSelection(TextSelection.create(view.state.doc, 1, 6))
      );
      expect(toggleLunarInlineFormatting(view, 'b').kind).toBe('applied');
      expect(getLunarSourceSnapshot(view.state)?.html).toBe(
        '<p><b>Alpha</b>!</p>'
      );
      expect(runLunarHistoryCommand(view, 'undo')).toBe(true);
      expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>Alpha!</p>');
      expect(runLunarHistoryCommand(view, 'redo')).toBe(true);
      expect(getLunarSourceSnapshot(view.state)?.html).toBe(
        '<p><b>Alpha</b>!</p>'
      );
      expect(runLunarHistoryCommand(view, 'undo')).toBe(true);
      view.dispatch(view.state.tr.insertText('Z', 1));
      expect(getLunarHistoryState(view.state)).toEqual({
        canUndo: true,
        canRedo: false,
      });
      expect(runLunarHistoryCommand(view, 'redo')).toBe(false);
      expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>ZAlpha!</p>');

      const eventCount = onHistoryStateChange.mock.calls.length;
      view.dispatch(
        view.state.tr.setSelection(TextSelection.create(view.state.doc, 2))
      );
      expect(onHistoryStateChange).toHaveBeenCalledTimes(eventCount);

      const element = new WtLunarEditor();
      element.view = view;
      element.readonly = true;
      expect(element.runHistory('undo')).toBe(false);
      expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>ZAlpha!</p>');
    } finally {
      view.destroy();
      mount.remove();
    }
  });
});
