import type { ComponentPropsWithoutRef } from "react";
import "./PanelResizer.scss";

type PanelResizerProps = Omit<
  ComponentPropsWithoutRef<"div">,
  | "aria-label"
  | "aria-orientation"
  | "aria-valuemax"
  | "aria-valuemin"
  | "aria-valuenow"
  | "role"
> &
  Readonly<{
    active?: boolean;
    label: string;
    max: number;
    min: number;
    orientation?: "horizontal" | "vertical";
    value: number;
  }>;

export function PanelResizer({
  active = false,
  className,
  label,
  max,
  min,
  orientation = "vertical",
  value,
  ...props
}: PanelResizerProps) {
  return (
    <div
      {...props}
      className={`panel-resizer${
        active ? " panel-resizer--active" : ""
      }${className ? ` ${className}` : ""}`}
      role="separator"
      aria-label={label}
      aria-orientation={orientation}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
    />
  );
}
