import type { ReactNode } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { AuthStatus } from "./AuthStatus";
import { useAuth } from "./useAuth";

export function RequireAuth({ fallback = <main className="auth-route-status"><AuthStatus /></main> }: Readonly<{
  fallback?: ReactNode;
}>) {
  const auth = useAuth();
  const location = useLocation();
  if (auth.phase === "loading" || auth.phase === "error") {
    return fallback;
  }
  if (!auth.user) {
    const next = location.pathname + location.search + location.hash;
    return <Navigate replace to={"/login?next=" + encodeURIComponent(next)} />;
  }
  return <Outlet key={auth.user.id} />;
}
