import { Suspense } from "react";
import { Outlet } from "react-router-dom";
import { PlatformSidebar } from "@/components/navigation/PlatformSidebar";
import { RouteLoadingFallback } from "@/components/common/loading/RouteLoadingFallback";
import { usePlatformNavigation } from "@/hooks/usePlatformNavigation";
import { useRouteMetadata } from "@/hooks/useRouteMetadata";

export default function App() {
  const { location, hidePlatformNavigation } = useRouteMetadata();
  const navigation = usePlatformNavigation(location.key, hidePlatformNavigation);

  return (
    <div className={`app-container${navigation.collapsed ? " is-navigation-collapsed" : ""}${navigation.navigationOpen ? " is-navigation-open" : ""}`}>
      {!hidePlatformNavigation && (
        <PlatformSidebar pathname={location.pathname} {...navigation} />
      )}
      <div className="app-content">
        <Suspense fallback={<RouteLoadingFallback />}>
          <Outlet />
        </Suspense>
      </div>
    </div>
  );
}
