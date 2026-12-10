import App from "../App";
import { lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { RequireAuth } from "@/auth/RequireAuth";
import { LoginPage } from "@/auth/LoginPage";
import { DocumentLayout } from "@/layouts/DocumentLayout";
import { HumanLoopLayout } from "@/layouts/HumanLoopLayout";

const DocumentLibraryPage = lazy(() => import("@/pages/DocumentLibraryPage"));
const UserManagementPage = lazy(() => import("@/auth/UserManagementPage"));
const DocumentWorkspacePage = lazy(() => import("@/pages/DocumentWorkspacePage"));
const OperationsLayout = lazy(() => import("@/layouts/OperationsLayout"));
const SearchPage = lazy(() => import("@/pages/SearchPage").then(module => ({ default: module.SearchPage })));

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
          { index: true, element: <Navigate to="/files-center" replace /> },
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
            path: "search",
            element: <OperationsLayout><SearchPage /></OperationsLayout>,
            handle: { title: "智能助手" },
          },
          { path: "*", element: <Navigate to="/files-center" replace /> },
        ],
      },
    ],
  },
]);

export default router;
