import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router-dom";
import router from "./app/router";
import { AppProviders } from "./app/providers/AppProviders";
import { AuthProvider } from "@/auth/AuthProvider";

import "@/assets/styles/index.scss";
import "@/assets/styles/workspace-theme.css";
import "@/auth/auth.css";

// The npm React wrappers register their bundled custom elements on demand.
createRoot(document.getElementById("lunar-agent-app")!).render(
  <AppProviders>
    <AuthProvider><RouterProvider router={router} /></AuthProvider>
  </AppProviders>,
);
