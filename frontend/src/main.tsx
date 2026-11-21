import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import { ConfigProvider } from "antd";
import { Provider } from "react-redux";
import router from "./app/router";
import { store } from "@studio/store";
import { theme } from "@studio/utils/app-integration";

import "@studio/assets/index.scss";
import "./app/styles.scss";

// The npm React wrappers register their bundled custom elements on demand.
createRoot(document.getElementById("lunar-agent-app")!).render(
  <Provider store={store}>
    <ConfigProvider theme={theme}>
      <RouterProvider router={router} />
    </ConfigProvider>
  </Provider>,
);
