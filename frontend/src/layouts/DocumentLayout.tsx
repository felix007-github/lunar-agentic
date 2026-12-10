import type { PropsWithChildren } from "react";

export function DocumentLayout({ children }: PropsWithChildren) {
  return <div className="studio-workspace">{children}</div>;
}
