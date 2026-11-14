jest.mock('mathlive', () => ({ MathfieldElement: class {} }), {
  virtual: true,
});

import { createLunarAgentEditor } from '../create-lunar-agent-editor';
import { getLunarSourceSnapshot } from '@mache-hangar/lunar-editor-core/source';
import { runLunarHistoryCommand } from '@mache-hangar/lunar-editor-core/history';

function rect(left: number, width: number): DOMRect {
  return {
    x: left,
    y: 0,
    top: 0,
    bottom: 100,
    left,
    right: left + width,
    width,
    height: 100,
    toJSON: () => ({}),
  };
}

it('resizes a table through the product extensions with synchronized source and history', () => {
  const mount = document.createElement('div');
  document.body.append(mount);
  const html =
    "<section data-type='material-facts'><table><tbody><tr><td>A&nbsp;B</td><td><b>Keep</b></td></tr></tbody></table></section>";
  const view = createLunarAgentEditor(mount, {
    html,
    editable: () => true,
    editorClass: () => '',
    onDocChanged: () => {},
  });
  view.scrollToSelection = jest.fn();
  try {
    const table = mount.querySelector('table')!;
    table.getBoundingClientRect = () => rect(0, 300);
    Array.from(table.rows[0].cells).forEach((cell, index) => {
      cell.getBoundingClientRect = () => rect(index * 150, 150);
    });
    table.dispatchEvent(new Event('pointerover', { bubbles: true }));
    const handle = mount.querySelector('.lunar-table-column-handle')!;
    expect(handle).not.toBeNull();
    handle.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'ArrowRight',
        bubbles: true,
        cancelable: true,
      })
    );
    const saved = getLunarSourceSnapshot(view.state);
    expect(saved?.status).toBe('synchronized');
    expect(saved?.html).toContain('width: 160px');
    expect(saved?.html).toContain('width: 140px');
    expect(saved?.html).toContain('A&nbsp;B');
    expect(saved?.html).toContain('<b>Keep</b>');
    expect(runLunarHistoryCommand(view, 'undo')).toBe(true);
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);
    expect(runLunarHistoryCommand(view, 'redo')).toBe(true);
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(saved?.html);
  } finally {
    view.destroy();
    mount.remove();
  }
});
