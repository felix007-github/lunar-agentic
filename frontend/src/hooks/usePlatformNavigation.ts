import { useEffect, useRef, useState } from "react";

const storageKey = "lunar-agent-navigation-collapsed-v1";

function initialCollapsed() {
  try {
    return window.localStorage.getItem(storageKey) === "true";
  } catch {
    return false;
  }
}

export function usePlatformNavigation(routeKey: string, hidden: boolean) {
  const [collapsed, setCollapsed] = useState(initialCollapsed);
  const [menuLocation, setMenuLocation] = useState<string | null>(null);
  const mobileToggle = useRef<HTMLButtonElement>(null);
  const navigationOpen = !hidden && menuLocation === routeKey;

  useEffect(() => {
    try {
      window.localStorage.setItem(storageKey, String(collapsed));
    } catch {
      // Navigation stays usable when browser storage is unavailable.
    }
  }, [collapsed]);

  return {
    collapsed,
    navigationOpen,
    mobileToggle,
    onCloseMenu: () => setMenuLocation(null),
    onToggleMenu: () => setMenuLocation(navigationOpen ? null : routeKey),
    onToggleCollapsed: () => setCollapsed((value) => !value),
  };
}
