import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { ConfigProvider } from "antd";
import { Provider } from "react-redux";
import router from "@/router";
import { store } from "@/store";
import { AppIntergration, theme } from "./utils/app-integration";

import "./assets/index.scss";

new AppIntergration({
  mounted: () => {
    createRoot(document.getElementById("lunar-agentic-app")!).render(
      <Provider store={store}>
        <ConfigProvider theme={theme}>
          <RouterProvider router={router} />
        </ConfigProvider>
      </Provider>,
    );
  }
});
