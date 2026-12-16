import App from "../App";
import { lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { RequireAuth } from "@/auth/RequireAuth";
import { LoginPage } from "@/auth/LoginPage";
import { DocumentLayout } from "@/layouts/DocumentLayout";
import { HumanLoopLayout } from "@/layouts/HumanLoopLayout";

const DocumentLibraryPage = lazy(() => import("@/pages/DocumentLibraryPage"));
const DashboardPage = lazy(() => import("@/pages/DashboardPage"));
const UserManagementPage = lazy(() => import("@/auth/UserManagementPage"));
const DocumentWorkspacePage = lazy(() => import("@/pages/DocumentWorkspacePage"));
const AssistantLayout = lazy(() => import("@/layouts/AssistantLayout"));
const AssistantPage = lazy(() => import("@/pages/AssistantPage").then(module => ({ default: module.AssistantPage })));

const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: <RequireAuth />,
    children: [
      {
        path: "/human-loop",
        element: <HumanLoopLayout />,
        children: [
          { index: true, element: <Navigate to="/files-center" replace /> },
          { path: ":id", element: <DocumentWorkspacePage />, handle: { title: "Human Loop" } },
        ],
      },
    ],
  },
  {
    path: "/",
    element: <App />,
    children: [
      {
        element: <RequireAuth fallback={null} />,
        children: [
          {
            index: true,
            element: <DocumentLayout><DashboardPage /></DocumentLayout>,
            handle: { title: "Dashboard" },
          },
          {
            path: "files-center",
            element: <DocumentLayout><DocumentLibraryPage /></DocumentLayout>,
            handle: { title: "Data Bank" },
          },
          {
            path: "users",
            element: <DocumentLayout><UserManagementPage /></DocumentLayout>,
            handle: { title: "Users" },
          },
          {
            path: "assistant",
            element: <AssistantLayout><AssistantPage /></AssistantLayout>,
            handle: { title: "智能助手" },
          },
          { path: "*", element: <Navigate to="/files-center" replace /> },
        ],
      },
    ],
  },
]);

export default router;
