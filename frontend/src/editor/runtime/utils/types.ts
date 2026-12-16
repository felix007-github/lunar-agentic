export type * from '@mache-hangar/lunar-editor-core/utils/types';
import type { RichEditorNodeClickDetail } from '@mache-hangar/lunar-editor-core/utils/types';

export type RichEditorTarget = RichEditorNodeClickDetail |
  ((root: HTMLElement) => HTMLElement | Range | undefined);

export type ReviewChangeAction = 'accept' | 'reject';

export type ReviewChangeResolvedDetail = {
  action: ReviewChangeAction;
  changeId?: string;
  pairedChangeId?: string;
  pageNumber?: number;
  remainingAddCount: number;
  remainingDelCount: number;
};

export type SelectionMenuAction = 'link' | 'comment';

export type SelectionMenuActionDetail = {
  action: SelectionMenuAction;
  selectedText: string;
  targetId?: string;
  url?: string;
};
