import App from "../App";
import LegacyLoopRoute from "./LegacyLoopRoute";
import { lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";

const DocumentLibraryPage = lazy(() => import("@/pages/DocumentLibraryPage"));
const DocumentWorkspacePage = lazy(() => import("@/pages/DocumentWorkspacePage"));
const DocumentLayout = lazy(() => import("@/layouts/DocumentLayout"));
const OperationsLayout = lazy(() => import("@/layouts/OperationsLayout"));
const SearchPage = lazy(() => import("@/pages/SearchPage").then(module => ({ default: module.SearchPage })));
const FlowsRoute = lazy(() => import("./FlowsRoute"));
const EvaluationsPage = lazy(() => import("@/pages/EvaluationsPage").then(module => ({ default: module.EvaluationsPage })));

const router = createBrowserRouter([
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
          { path: "/search", element: <SearchPage />, handle: { title: "法律搜索" } },
          { path: "/flows", element: <FlowsRoute />, handle: { title: "对话流程" } },
          { path: "/evaluations", element: <EvaluationsPage />, handle: { title: "固定任务评测" } },
        ],
      },
      ...['agent', 'review', 'flow', 'chat', 'memory', 'evolution'].map(path => ({ path: '/' + path, element: <LegacyLoopRoute /> })),
      { path: '*', element: <Navigate replace to="/files-center" /> },
    ],
  },
]);

export default router;
