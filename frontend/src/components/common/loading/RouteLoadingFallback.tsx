import NProgress from "nprogress";
import { useEffect } from "react";
import PageLoading from "./PageLoading";

export function RouteLoadingFallback() {
  useEffect(() => {
    NProgress.start();
    return () => { NProgress.done(); };
  }, []);
  return <PageLoading startup />;
}
