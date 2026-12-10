import { useCallback, useEffect, useRef, useState, type PropsWithChildren } from "react";
import { message, Modal, notification } from "antd";
import { store } from "@/store";
import { cancelSessionRequests, SESSION_EXPIRED_EVENT } from "@/services/authenticated-fetch.mjs";
import { AuthContext, type AuthState } from "./AuthContext";
import { authApi, AuthRequestError } from "./auth-api";
import { selectSessionCacheOwner } from "./session-cache";
import type { AccountCredentials, AuthUser } from "./types";

const anonymousRegistration = { setupRequired: false, registrationEnabled: true };

export function AuthProvider({ children }: PropsWithChildren) {
  const [state, setState] = useState<AuthState>({ phase: "loading", user: null, registration: null, error: "" });
  const currentUser = useRef<AuthUser | null>(null);
  const generation = useRef(0);
  const pendingMutation = useRef<Promise<unknown> | null>(null);
  const channel = useRef<BroadcastChannel | null>(null);

  const setIdentity = useCallback((user: AuthUser | null) => {
    if (currentUser.current?.id !== user?.id || user === null) {
      cancelSessionRequests();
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

  const expire = useCallback(() => {
    generation.current += 1;
    setIdentity(null);
    setState({ phase: "anonymous", user: null, registration: anonymousRegistration, error: "" });
  }, [setIdentity]);

  const refresh = useCallback(() => {
    const request = ++generation.current;
    // Wait for this tab's Set-Cookie response before reading the shared session.
    return (pendingMutation.current ?? Promise.resolve()).catch(() => undefined).then(() => authApi.me()).then(async user => {
      const registration = user ? null : await authApi.status();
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
        expire();
        // Broadcast delivery can lag behind a newer login in another tab.
        setState(previous => ({ ...previous, phase: "loading" }));
        void refresh();
      };
    }
    window.addEventListener("focus", revalidate);
    document.addEventListener("visibilitychange", revalidate);
    function restored(event: PageTransitionEvent) {
      if (event.persisted) {
        expire();
        setState(previous => ({ ...previous, phase: "loading" }));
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
  }, [expire, refresh, revalidate]);

  function mutate<T>(operation: () => Promise<T>) {
    // An old logout response must finish clearing its cookie before a new login
    // writes one. Rejections leave the queue available for the next attempt.
    const result = (pendingMutation.current ?? Promise.resolve()).catch(() => undefined).then(operation);
    pendingMutation.current = result;
    return result.finally(() => {
      if (pendingMutation.current === result) pendingMutation.current = null;
    });
  }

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
