import { Suspense } from "react";
import { Outlet } from "react-router-dom";
import { RouteLoadingFallback } from "@/components/common/loading/RouteLoadingFallback";
import { useRouteMetadata } from "@/hooks/useRouteMetadata";
import { DocumentLayout } from "./DocumentLayout";

export function HumanLoopLayout() {
  useRouteMetadata();

  return (
    <div className="app-container">
      <div className="app-content">
        <Suspense fallback={<RouteLoadingFallback />}>
          <DocumentLayout><Outlet /></DocumentLayout>
        </Suspense>
      </div>
    </div>
  );
}
