import { Alert, Spin } from "antd";
import { UiButton } from "@/components/common/UiButton";
import { useAuth } from "./useAuth";

export function AuthStatus() {
  const auth = useAuth();
  return (
    <main className="auth-page auth-status-page" aria-live="polite" aria-busy={auth.phase === "loading"}>
      <section className="auth-card auth-status-card">
        {auth.phase === "error" ? <>
          <h1>暂时无法连接</h1>
          <Alert type="error" message={auth.error} showIcon />
          <UiButton onPress={() => { void auth.refresh(); }}>重新连接</UiButton>
        </> : <><Spin /><p>正在确认登录状态…</p></>}
      </section>
    </main>
  );
}
