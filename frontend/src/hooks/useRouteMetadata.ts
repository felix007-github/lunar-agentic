import NProgress from "nprogress";
import { useEffect } from "react";
import { useLocation, useMatches } from "react-router-dom";

NProgress.configure({ showSpinner: false });

export function useRouteMetadata() {
  const location = useLocation();
  const matches = useMatches();

  useEffect(() => { NProgress.done(); }, [location]);

  useEffect(() => {
    const title = [...matches].reverse().map((match) => match.handle)
      .find((handle): handle is { title: string } => (
        typeof handle === "object" && handle !== null &&
        "title" in handle && typeof handle.title === "string"
      ))?.title;
    document.title = title ? `${title} - Lunar Agent` : "Lunar Agent";
  }, [matches]);

  return location;
}
