import type { ThemeConfig } from "antd";
import "./workspace-theme.css";

// Local providers also carry these tokens to AntD portals outside page roots.
export const workspaceTheme: ThemeConfig = {
  token: {
    colorPrimary: "#31584f",
    colorText: "#293e38",
    colorTextSecondary: "#64756f",
    colorBorder: "#d5dfd8",
    colorBgElevated: "#fffefa",
    colorPrimaryBg: "#e9efe9",
    borderRadius: 8,
  },
};

export const workspaceSurfaceTheme: ThemeConfig = {
  ...workspaceTheme,
  token: {
    ...workspaceTheme.token,
    colorBgContainer: "#fffefa",
    colorPrimaryBg: "#e9eee8",
  },
};
