import { h } from '@stencil/core';
import type { SelectionMenuAction } from '@/utils/types';
import type { SelectionMenuState } from './selection-menu';
import { SVGS } from './selection-menu-svg';

type SelectionMenuProps = {
  state: SelectionMenuState;
  onAction: (action: SelectionMenuAction) => void;
};

export function SelectionMenu({ state, onAction }: SelectionMenuProps) {
  if (!state.visible) {
    return null;
  }

  const handleMouseDown = (event: MouseEvent) => {
    event.preventDefault();
    event.stopPropagation();
  };

  const handleActionClick = (event: MouseEvent, action: SelectionMenuAction) => {
    event.preventDefault();
    event.stopPropagation();
    onAction(action);
  };

  return (
    <div
      class="rich-editor-selection-menu"
      style={{
        left: `${state.left}px`,
        top: `${state.top}px`,
        transform: 'translateX(-100%)',
      }}
      title="Anchor link"
      contentEditable={false}
      onMouseDown={handleMouseDown}
    >
      <button
        class="rich-editor-selection-menu__button rich-editor-selection-menu__button--ai"
        type="button"
        onClick={(event) => handleActionClick(event, 'link')}
      >
        <span innerHTML={SVGS.link}></span>
      </button>
      {/* <button
        class="rich-editor-selection-menu__button"
        type="button"
        title="Comment"
        onClick={(event) => handleActionClick(event, 'comment')}
      >
        <span class="rich-editor-selection-menu__comment-icon" aria-hidden="true"></span>
      </button> */}
    </div>
  );
}
