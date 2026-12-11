import { WtNotificationService, type WtNotificationOptions } from "@mache-hangar/components/react";

function open(options: WtNotificationOptions) {
  const defaultDuration = options.type === "warning" || options.type === "error" ? 5000 : 3000;
  return WtNotificationService.open({ ...options, duration: options.duration ?? defaultDuration });
}

export const notify = {
  open,
  success: (message: string) => open({ type: "success", message }),
  info: (message: string) => open({ type: "info", message }),
  warning: (message: string) => open({ type: "warning", message }),
  error: (message: string) => open({ type: "error", message }),
};
