import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import router from "./app/router";
import { AppProviders } from "./app/providers/AppProviders";

import "@/assets/styles/index.scss";
import "@/assets/styles/workspace-theme.css";

// The npm React wrappers register their bundled custom elements on demand.
createRoot(document.getElementById("lunar-agent-app")!).render(
  <AppProviders>
    <RouterProvider router={router} />
  </AppProviders>,
);
