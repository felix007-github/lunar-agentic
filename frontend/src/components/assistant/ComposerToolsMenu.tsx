import { WtIcon } from "@mache-hangar/components/react";
import { Popover } from "antd";
import { useId, useRef, useState, type KeyboardEvent } from "react";
import type { AssistantTool } from "../../models/assistant/types";
import "./composer-tools-menu.scss";

type ComposerTool = AssistantTool & { id?: string; testId?: string };

export function ComposerToolsMenu({ disabled = false, label, items }: Readonly<{
  disabled?: boolean;
  label: string;
  items: readonly ComposerTool[];
}>) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const visible = open && !disabled;

  function closeMenu() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  function handleMenuKey(event: KeyboardEvent<HTMLElement>) {
    if (event.key === "Escape" && visible) {
      event.preventDefault();
      event.stopPropagation();
      closeMenu();
      return;
    }
    if (event.currentTarget !== menu.current || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
    const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
    if (!buttons.length) return;
    event.preventDefault();
    const index = buttons.indexOf(event.target as HTMLButtonElement);
    const step = event.key === "ArrowDown" ? 1 : buttons.length - 1;
    buttons[(index + step) % buttons.length]?.focus();
  }

  return (
    <Popover
      arrow={false}
      classNames={{ root: "composer-tools-popover" }}
      content={
        <div
          id={menuId}
          ref={menu}
          className={items.some(item => item.description) ? "composer-tools-menu composer-tools-menu--described" : "composer-tools-menu"}
          role="menu"
          aria-label={label}
          onKeyDown={handleMenuKey}
        >
          {items.map(item => (
            <button
              key={item.key}
              id={item.id}
              className={item.description ? "composer-tools-menu__item composer-tools-menu__item--described" : "composer-tools-menu__item"}
              type="button"
              role="menuitem"
              data-testid={item.testId}
              disabled={item.disabled}
              onClick={() => {
                closeMenu();
                void item.onSelect();
              }}
            >
              {item.icon ? <span className="composer-tools-menu__icon" aria-hidden="true">{item.icon}</span> : null}
              <span className="composer-tools-menu__text">
                <strong>{item.label}</strong>
                {item.description ? <small>{item.description}</small> : null}
              </span>
            </button>
          ))}
        </div>
      }
      destroyOnHidden
      open={visible}
      placement="topLeft"
      trigger="click"
      onOpenChange={next => setOpen(next && !disabled)}
      afterOpenChange={shown => {
        if (shown) menu.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus({ preventScroll: true });
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="composer-tools-menu__trigger"
        aria-label={label}
        aria-haspopup="menu"
        aria-controls={visible ? menuId : undefined}
        aria-expanded={visible}
        disabled={disabled}
        onKeyDown={handleMenuKey}
      >
        <WtIcon name="add" size="18px" aria-hidden="true" />
      </button>
    </Popover>
  );
}
