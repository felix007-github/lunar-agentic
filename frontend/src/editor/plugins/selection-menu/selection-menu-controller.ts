import {
  EMPTY_SELECTION_MENU_STATE,
  findSelectionScrollContainer,
  getSelectionMenuState,
  registerSelectionMenuListeners,
  selectionBelongsToEditor,
  type SelectionMenuState,
} from './selection-menu';
type SelectionMenuControllerOptions = {
  getHostEl: () => HTMLElement;
  getEditorEl: () => HTMLElement | undefined;
  getState: () => SelectionMenuState;
  setState: (state: SelectionMenuState) => void;
};
export class SelectionMenuController {
  private readonly options: SelectionMenuControllerOptions;
  private selectionToolbarTimer?: number;
  private selectionToolbarFrame?: number;
  private isMouseSelecting = false;
  private scrollContainer?: HTMLElement;
  private scrollTargets = new Set<HTMLElement>();
  private teardownListeners?: () => void;
  constructor(options: SelectionMenuControllerOptions) {
    this.options = options;
  }
  connect() {
    this.updateScrollContainer();
    this.teardownListeners = registerSelectionMenuListeners({
      onSelectionChange: this.handleDocumentSelectionChange,
      onMouseUp: this.handleDocumentMouseUp,
      onResize: this.handleWindowResize,
    });
  }
  disconnect() {
    this.clearTimers();
    this.isMouseSelecting = false;
    this.setScrollTargets([]);
    this.scrollContainer = undefined;
    this.teardownListeners?.();
    this.teardownListeners = undefined;
  }
  getScrollContainer() {
    this.updateScrollContainer();
    return this.scrollContainer || this.options.getEditorEl();
  }
  updateScrollContainer() {
    const editorEl = this.options.getEditorEl();
    this.scrollContainer = findSelectionScrollContainer(editorEl) || editorEl;
    this.setScrollTargets([editorEl, this.scrollContainer]);
  }
  hide() {
    if (!this.options.getState().visible) {
      return;
    }
    this.options.setState(EMPTY_SELECTION_MENU_STATE);
  }
  onEditorMouseDown = () => {
    this.isMouseSelecting = true;
    this.hide();
  };
  onEditorMouseUp = () => {
    this.isMouseSelecting = false;
    this.scheduleUpdate();
  };
  onEditorKeyUp = () => {
    this.scheduleUpdate();
  };
  private clearTimers() {
    if (this.selectionToolbarTimer !== undefined) {
      window.clearTimeout(this.selectionToolbarTimer);
      this.selectionToolbarTimer = undefined;
    }
    if (this.selectionToolbarFrame !== undefined) {
      window.cancelAnimationFrame(this.selectionToolbarFrame);
      this.selectionToolbarFrame = undefined;
    }
  }
  private setScrollTargets(targets: Array<HTMLElement | undefined>) {
    const nextTargets = new Set(
      targets.filter((target): target is HTMLElement => Boolean(target))
    );
    for (const target of this.scrollTargets) {
      if (!nextTargets.has(target)) {
        target.removeEventListener('scroll', this.handleEditorScroll);
      }
    }
    for (const target of nextTargets) {
      if (!this.scrollTargets.has(target)) {
        target.addEventListener('scroll', this.handleEditorScroll, {
          passive: true,
        });
      }
    }
    this.scrollTargets = nextTargets;
  }
  private scheduleUpdate(delay = 120) {
    if (this.selectionToolbarTimer !== undefined) {
      window.clearTimeout(this.selectionToolbarTimer);
    }
    this.selectionToolbarTimer = window.setTimeout(() => {
      this.selectionToolbarTimer = undefined;
      this.update();
    }, delay);
  }
  private update() {
    this.updateScrollContainer();
    this.options.setState(
      getSelectionMenuState(
        this.options.getHostEl(),
        this.options.getEditorEl(),
        window.getSelection(),
        this.scrollContainer
      )
    );
  }
  private handleDocumentSelectionChange = () => {
    const selection = window.getSelection();
    if (
      !selection ||
      !selectionBelongsToEditor(this.options.getEditorEl(), selection)
    ) {
      this.hide();
    }
  };
  private handleWindowResize = () => {
    this.scheduleUpdate(60);
  };
  private handleEditorScroll = () => {
    if (this.selectionToolbarFrame !== undefined) {
      return;
    }
    this.selectionToolbarFrame = window.requestAnimationFrame(() => {
      this.selectionToolbarFrame = undefined;
      this.update();
    });
  };
  private handleDocumentMouseUp = () => {
    if (!this.isMouseSelecting) {
      return;
    }
    this.isMouseSelecting = false;
    this.scheduleUpdate();
  };
}
