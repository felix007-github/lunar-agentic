import App from "../App";
import LegacyLoopRoute from "../LegacyLoopRoute";
import { lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";

const FilesCenter = lazy(() => import("@studio/pages/files-center/index"));
const HumanLoop = lazy(() => import("@studio/pages/human-loop/index"));
const StudioLayout = lazy(() => import("@studio/StudioLayout"));
const LoopLayout = lazy(() => import("@/modules/loop/LoopLayout"));
const SearchPage = lazy(() => import("@/modules/loop/pages/SearchPage").then(module => ({ default: module.SearchPage })));
const FlowsPage = lazy(() => import("@/modules/loop/pages/FlowsPage").then(module => ({ default: module.FlowsPage })));
const EvaluationsPage = lazy(() => import("@/modules/loop/pages/EvaluationsPage").then(module => ({ default: module.EvaluationsPage })));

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
        element: <StudioLayout />,
        children: [
          { path: "/files-center", element: <FilesCenter />, handle: { title: "Files Center" } },
          { path: "/human-loop/:id", element: <HumanLoop />, handle: { title: "Human Loop" } },
        ],
      },
      {
        element: <LoopLayout />,
        children: [
          { path: "/search", element: <SearchPage />, handle: { title: "法律搜索" } },
          { path: "/flows", element: <FlowsPage />, handle: { title: "对话流程" } },
          { path: "/evaluations", element: <EvaluationsPage />, handle: { title: "固定任务评测" } },
        ],
      },
      ...['agent', 'review', 'flow', 'chat', 'memory', 'evolution'].map(path => ({ path: '/' + path, element: <LegacyLoopRoute /> })),
      { path: '*', element: <Navigate replace to="/files-center" /> },
    ],
  },
]);

export default router;
