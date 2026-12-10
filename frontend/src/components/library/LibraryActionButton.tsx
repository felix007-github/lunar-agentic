import type { ReactNode } from "react";
import { UiButton } from "@/components/common/UiButton";

export function LibraryActionButton({ label, icon, onPress, danger = false, disabled = false, menuId, expanded }: {
  label: string;
  icon: ReactNode;
  onPress: () => void;
  danger?: boolean;
  disabled?: boolean;
  menuId?: string;
  expanded?: boolean;
}) {
  return <UiButton size="small" plain aria-label={label} onPress={onPress} disabled={disabled}
    className={"library-icon-action" + (danger ? " library-delete-action" : "")}
    aria-haspopup={menuId ? "menu" : undefined} aria-expanded={expanded} aria-controls={expanded ? menuId : undefined}>
    <span slot="before" aria-hidden="true">{icon}</span>
  </UiButton>;
}
