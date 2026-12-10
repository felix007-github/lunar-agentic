import { Suspense } from "react";
import { Outlet } from "react-router-dom";
import { PlatformSidebar } from "@/components/navigation/PlatformSidebar";
import { RouteLoadingFallback } from "@/components/common/loading/RouteLoadingFallback";
import { usePlatformNavigation } from "@/hooks/usePlatformNavigation";
import { useRouteMetadata } from "@/hooks/useRouteMetadata";

export default function App() {
  const location = useRouteMetadata();
  const navigation = usePlatformNavigation(location.key);

  return (
    <div className={`app-container${navigation.collapsed ? " is-navigation-collapsed" : ""}${navigation.navigationOpen ? " is-navigation-open" : ""}`}>
      <PlatformSidebar pathname={location.pathname} {...navigation} />
      <div className="app-content">
        <Suspense fallback={<RouteLoadingFallback />}>
          <Outlet />
        </Suspense>
      </div>
    </div>
  );
}
