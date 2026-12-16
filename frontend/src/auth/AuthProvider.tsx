import { useCallback, useEffect, useRef, useState, type PropsWithChildren } from "react";
import { message, Modal, notification } from "antd";
import { store } from "@/store";
import { cancelSessionRequests, SESSION_EXPIRED_EVENT, sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { AuthContext, type AuthState } from "./AuthContext";
import { authApi, AuthRequestError } from "./auth-api";
import { selectSessionCacheOwner } from "./session-cache";
import type { AccountCredentials, AuthUser } from "./types";

const activityEvents = ["pointerdown", "keydown", "wheel", "input", "click"] as const;
const renewalInterval = 60_000;

function checkRegistration() {
  return authApi.status().catch(() => null);
}

export function AuthProvider({ children }: PropsWithChildren) {
  const [state, setState] = useState<AuthState>({ phase: "loading", user: null, registration: null, error: "" });
  const currentUser = useRef<AuthUser | null>(null);
  const generation = useRef(0);
  const pendingMutation = useRef<Promise<unknown> | null>(null);
  const channel = useRef<BroadcastChannel | null>(null);
  const nextRenewal = useRef(0);

  const setIdentity = useCallback((user: AuthUser | null) => {
    if (currentUser.current?.id !== user?.id || user === null) {
      cancelSessionRequests();
      nextRenewal.current = 0;
      selectSessionCacheOwner(user?.id ?? null);
      store.dispatch({ type: "auth/sessionCleared" });
      Modal.destroyAll();
      message.destroy();
      notification.destroy();
      document.querySelectorAll(".wt-notification-service__container > wt-notification").forEach(element => {
        element.dispatchEvent(new CustomEvent("wt-close"));
      });
    }
    currentUser.current = user;
  }, []);

  const clearSession = useCallback((phase: "loading" | "anonymous") => {
    const request = ++generation.current;
    setIdentity(null);
    setState({ phase, user: null, registration: null, error: "" });
    return request;
  }, [setIdentity]);

  const expire = useCallback(() => {
    const request = clearSession("anonymous");
    void checkRegistration().then(registration => {
      if (request === generation.current) setState(previous => ({ ...previous, registration }));
    });
  }, [clearSession]);

  const refresh = useCallback(() => {
    const request = ++generation.current;
    // Wait for this tab's Set-Cookie response before reading the shared session.
    return (pendingMutation.current ?? Promise.resolve()).catch(() => undefined).then(() => authApi.me()).then(async user => {
      const registration = user ? null : await checkRegistration();
      if (request !== generation.current) return;
      setIdentity(user);
      setState({ phase: user ? "authenticated" : "anonymous", user, registration, error: "" });
    }).catch(error => {
      if (request !== generation.current) return;
      setIdentity(null);
      setState({ phase: "error", user: null, registration: null, error: error instanceof Error ? error.message : "无法确认登录状态，请重试。" });
    });
  }, [setIdentity]);

  const revalidate = useCallback(async () => {
    if (!currentUser.current || pendingMutation.current || document.visibilityState === "hidden") return;
    const request = ++generation.current;
    try {
      const user = await authApi.me();
      if (request !== generation.current) return;
      if (!user) expire();
      else {
        setIdentity(user);
        setState(previous => ({ ...previous, phase: "authenticated", user }));
      }
    } catch {
      // A temporary connection failure is different from a rejected session.
    }
  }, [expire, setIdentity]);

  const mutate = useCallback(<T,>(operation: () => Promise<T>, signal?: AbortSignal) => {
    // Keep Cookie writes in order, including across tabs when Web Locks are available.
    const result = (pendingMutation.current ?? Promise.resolve()).catch(() => undefined).then(() =>
      navigator.locks?.request("lunar-session-cookie", { signal }, operation) ?? operation()
    );
    pendingMutation.current = result;
    return result.finally(() => {
      if (pendingMutation.current === result) pendingMutation.current = null;
    });
  }, []);

  useEffect(() => {
    void refresh();
    const expired = () => {
      expire();
      channel.current?.postMessage("signed-out");
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    if (typeof BroadcastChannel !== "undefined") {
      const accountChannel = new BroadcastChannel("lunar-account");
      channel.current = accountChannel;
      accountChannel.onmessage = () => {
        // Broadcast delivery can lag behind a newer login in another tab.
        clearSession("loading");
        void refresh();
      };
    }
    window.addEventListener("focus", revalidate);
    document.addEventListener("visibilitychange", revalidate);
    function restored(event: PageTransitionEvent) {
      if (event.persisted) {
        clearSession("loading");
        void refresh();
      } else void revalidate();
    }
    window.addEventListener("pageshow", restored);
    const timer = window.setInterval(revalidate, 60_000);
    return () => {
      generation.current += 1;
      window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
      window.removeEventListener("focus", revalidate);
      window.removeEventListener("pageshow", restored);
      document.removeEventListener("visibilitychange", revalidate);
      window.clearInterval(timer);
      channel.current?.close();
      channel.current = null;
    };
  }, [clearSession, expire, refresh, revalidate]);

  useEffect(() => {
    const lifetime = new AbortController();

    function renewOnActivity(event: Event) {
      if (!event.isTrusted || document.visibilityState !== "visible" || !currentUser.current || pendingMutation.current) return;
      const observedAt = performance.now();
      if (observedAt < nextRenewal.current) return;
      nextRenewal.current = observedAt + renewalInterval;
      const signal = sessionRequestSignal(AbortSignal.any([lifetime.signal, AbortSignal.timeout(10_000)]));
      void mutate(async () => {
        if (!signal.aborted) await authApi.renew(signal);
      }, signal).catch(error => {
        if (!signal.aborted && error instanceof AuthRequestError && error.status === 401) void revalidate();
      });
    }

    for (const event of activityEvents) {
      window.addEventListener(event, renewOnActivity, { capture: true, passive: true });
    }
    return () => {
      lifetime.abort();
      for (const event of activityEvents) window.removeEventListener(event, renewOnActivity, true);
    };
  }, [mutate, revalidate]);

  async function authenticate(mode: "login" | "register", credentials: AccountCredentials) {
    const request = ++generation.current;
    const { user } = await mutate(() => authApi[mode](credentials));
    channel.current?.postMessage("session-changed");
    if (request !== generation.current) return;
    setIdentity(user);
    setState({ phase: "authenticated", user, registration: null, error: "" });
  }

  async function logout() {
    const request = ++generation.current;
    try {
      await mutate(() => authApi.logout());
    } catch (error) {
      if (request !== generation.current) return;
      if (!(error instanceof AuthRequestError && error.status === 401)) throw error;
    }
    channel.current?.postMessage("signed-out");
    if (request !== generation.current) return;
    expire();
  }

  function retry() {
    setState(previous => ({ ...previous, phase: "loading", error: "" }));
    return refresh();
  }

  return (
    <AuthContext.Provider value={{ ...state, refresh: retry, revalidate, login: credentials => authenticate("login", credentials), register: credentials => authenticate("register", credentials), logout }}>
      {children}
    </AuthContext.Provider>
  );
}
