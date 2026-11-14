import type { SelectionMenuState } from '../plugins/selection-menu/selection-menu';
import { SVGS } from '../plugins/selection-menu/selection-menu-svg';
import type { SelectionMenuAction } from '../runtime/utils/types';
import type { MouseEvent } from 'react';

export function SelectionMenu({
  state,
  onAction,
}: {
  state: SelectionMenuState;
  onAction: (action: SelectionMenuAction) => void;
}) {
  if (!state.visible) return null;
  const stopSelectionChange = (event: MouseEvent) => {
    event.preventDefault();
    event.stopPropagation();
  };
  return (
    <div
      className="rich-editor-selection-menu"
      style={{
        left: state.left,
        top: state.top,
        transform: 'translateX(-100%)',
      }}
      contentEditable={false}
      onMouseDown={stopSelectionChange}
    >
      <button
        className="rich-editor-selection-menu__button rich-editor-selection-menu__button--ai"
        type="button"
        aria-label="Create selection link"
        onClick={(event) => {
          stopSelectionChange(event);
          onAction('link');
        }}
      >
        <span dangerouslySetInnerHTML={{ __html: SVGS.link }} />
      </button>
    </div>
  );
}
