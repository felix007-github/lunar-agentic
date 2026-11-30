import { WtButton } from "@mache-hangar/components/react";
import type { ComponentProps } from "react";

type UiButtonProps = Omit<
  ComponentProps<typeof WtButton>,
  "onClick" | "onClickBtn" | "onKeyDown" | "onKeyUp"
> & {
  onPress: () => void;
};

/** WT's host is not a native button; keep disabled and keyboard behavior together. */
export function UiButton({
  onPress,
  disabled = false,
  loading = false,
  size = "small",
  ...props
}: UiButtonProps) {
  function activate() {
    if (!disabled && !loading) onPress();
  }
  return (
    <WtButton
      {...props}
      size={size}
      disabled={disabled}
      loading={loading}
      role="button"
      tabIndex={disabled || loading ? -1 : 0}
      aria-disabled={disabled || loading}
      aria-busy={loading}
      onClickBtn={activate}
      onKeyDown={(event) => {
        if (event.key === " " || event.key === "Enter") event.preventDefault();
        if (event.key === "Enter" && !event.repeat) activate();
      }}
      onKeyUp={(event) => {
        if (event.key === " ") {
          event.preventDefault();
          activate();
        }
      }}
    />
  );
}
