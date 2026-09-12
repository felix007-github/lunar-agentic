import App from "@/App";
import { lazy } from "react";
import { createBrowserRouter, Navigate } from "react-router-dom";

const Preview = lazy(() => import("@/pages/preview/index"));
const FilesCenter = lazy(() => import("@/pages/files-center/index"));
const HumanLoop = lazy(() => import("@/pages/human-loop/index"));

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
        path: "/preview/:id",
        element: <Preview />,
        handle: { title: "Preview" },
      },
      {
        path: "/files-center",
        element: <FilesCenter />,
        handle: { title: "Files Center" },
      },
      {
        path: "/human-loop/:id",
        element: <HumanLoop />,
        handle: { title: "Human Loop" },
      },
    ],
  },
]);

export default router;
