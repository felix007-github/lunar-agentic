// @ts-nocheck
import { SelectionMenuController } from '../plugins/selection-menu/selection-menu-controller';
import { EMPTY_SELECTION_MENU_STATE } from '../plugins/selection-menu/selection-menu';

describe('SelectionMenuController', () => {
  it('tracks both the editor and its outer scroll container', () => {
    const host = document.createElement('div');
    const editor = document.createElement('div');
    host.style.overflowY = 'auto';
    host.append(editor);
    document.body.append(host);
    Object.defineProperties(host, {
      scrollHeight: { configurable: true, value: 200 },
      clientHeight: { configurable: true, value: 100 },
    });
    const originalGetComputedStyle = window.getComputedStyle;
    const computedStyle = jest
      .spyOn(window, 'getComputedStyle')
      .mockImplementation((element) =>
        element === host
          ? ({
              overflow: 'visible',
              overflowX: 'visible',
              overflowY: 'auto',
            } as CSSStyleDeclaration)
          : originalGetComputedStyle(element)
      );
    const editorAddListener = jest.spyOn(editor, 'addEventListener');
    const editorRemoveListener = jest.spyOn(editor, 'removeEventListener');
    const hostAddListener = jest.spyOn(host, 'addEventListener');
    const hostRemoveListener = jest.spyOn(host, 'removeEventListener');
    const controller = new SelectionMenuController({
      getHostEl: () => host,
      getEditorEl: () => editor,
      getState: () => EMPTY_SELECTION_MENU_STATE,
      setState: jest.fn(),
    });

    controller.connect();

    expect(editorAddListener).toHaveBeenCalledWith(
      'scroll',
      expect.any(Function),
      { passive: true }
    );
    expect(hostAddListener).toHaveBeenCalledWith(
      'scroll',
      expect.any(Function),
      { passive: true }
    );

    controller.disconnect();

    expect(editorRemoveListener).toHaveBeenCalledWith(
      'scroll',
      expect.any(Function)
    );
    expect(hostRemoveListener).toHaveBeenCalledWith(
      'scroll',
      expect.any(Function)
    );
    computedStyle.mockRestore();
    host.remove();
  });
});
