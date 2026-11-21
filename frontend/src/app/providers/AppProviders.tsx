import type { PropsWithChildren } from "react";
import { ConfigProvider } from "antd";
import { Provider } from "react-redux";
import { store } from "@/store";
import { theme } from "@/assets/styles/theme";

export function AppProviders({ children }: PropsWithChildren) {
  return (
    <Provider store={store}>
      <ConfigProvider theme={theme}>{children}</ConfigProvider>
    </Provider>
  );
}
