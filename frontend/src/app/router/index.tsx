import App from "../App";
import { lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";
import { RequireAuth } from "@/auth/RequireAuth";
import { LoginPage } from "@/auth/LoginPage";

const DocumentLibraryPage = lazy(() => import("@/pages/DocumentLibraryPage"));
const DocumentWorkspacePage = lazy(() => import("@/pages/DocumentWorkspacePage"));
const DocumentLayout = lazy(() => import("@/layouts/DocumentLayout"));
const OperationsLayout = lazy(() => import("@/layouts/OperationsLayout"));
const SearchPage = lazy(() => import("@/pages/SearchPage").then(module => ({ default: module.SearchPage })));
const CitationsPage = lazy(() => import("@/pages/CitationsPage"));

const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: <RequireAuth />,
    children: [
      {
        path: "/",
        element: <App />,
        children: [
          {
            index: true,
            element: <Navigate to="/files-center" replace />,
          },
          {
            element: <DocumentLayout />,
            children: [
              { path: "/files-center", element: <DocumentLibraryPage />, handle: { title: "Files Center" } },
              { path: "/human-loop/:id", element: <DocumentWorkspacePage />, handle: { title: "Human Loop", hidePlatformNavigation: true } },
            ],
          },
          {
            element: <OperationsLayout />,
            children: [
              { path: "/search", element: <SearchPage />, handle: { title: "智能助手" } },
            ],
          },
          { path: "/citations", element: <CitationsPage />, handle: { title: "引用标注" } },
          { path: "/citations/:id", element: <CitationsPage />, handle: { title: "引用标注" } },
          { path: '*', element: <Navigate replace to="/files-center" /> },
        ],
      },
    ],
  },
]);

export default router;
