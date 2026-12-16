import { useRef, useState, type FormEvent } from "react";
import { Alert, Input } from "antd";
import { Link, Navigate, useSearchParams } from "react-router-dom";
import { UiButton } from "@/components/common/UiButton";
import { AuthStatus } from "./AuthStatus";
import { isValidPasswordLength, MIN_PASSWORD_LENGTH, PASSWORD_INPUT_LIMIT, PASSWORD_LENGTH_ERROR } from "./password";
import { safeReturnPath } from "./safe-return.mjs";
import { useAuth } from "./useAuth";

export function LoginPage() {
  const auth = useAuth();
  const [query] = useSearchParams();
  const wantsRegistration = query.get("mode") === "register";
  const registrationEnabled = auth.registration?.registrationEnabled;
  const registering = registrationEnabled === true && wantsRegistration;
  const { hostname, origin, protocol } = window.location;
  const prefillLocalLogin = import.meta.env.DEV && !wantsRegistration && protocol === "http:"
    && (hostname === "127.0.0.1" || hostname === "localhost");
  const form = useRef<HTMLFormElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const canSubmit = auth.phase === "anonymous" && !busy;
  const next = safeReturnPath(query.get("next"), origin);
  const modeQuery = new URLSearchParams({ next, ...(registering ? {} : { mode: "register" }) });

  if (auth.phase === "authenticated" && auth.user) return <Navigate to={next} replace />;
  if (wantsRegistration && registrationEnabled === false) {
    return <Navigate to={"/login?" + new URLSearchParams({ next })} replace />;
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;
    const values = new FormData(event.currentTarget);
    const username = String(values.get("username") ?? "").trim();
    const password = String(values.get("password") ?? "");
    if (registering && !isValidPasswordLength(password)) {
      setError(PASSWORD_LENGTH_ERROR);
      return;
    }
    if (registering && password !== String(values.get("confirmPassword") ?? "")) {
      setError("两次输入的密码不一致。");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const displayName = String(values.get("displayName") ?? "").trim();
      await auth[registering ? "register" : "login"]({ username, password, ...(displayName ? { displayName } : {}) });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "操作失败，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="auth-title">
        <Link to="/login" className="auth-brand">Lunar Agent<span>WORKSPACE</span></Link>
        <div className="auth-introduction">
          <p className="auth-eyebrow">你的专属工作空间</p>
          <h1 id="auth-title">{registering ? "创建账号" : "欢迎回来"}</h1>
          <p>{registering ? "将文档、对话与思考，留在自己的空间。" : "登录后，继续你的文档与 AI 工作。"}</p>
        </div>
        {registering && auth.registration?.setupRequired && <Alert className="auth-notice" type="info" showIcon message="首个账号将成为管理员，并接收平台已有资料。" />}
        {error && <Alert className="auth-notice" type="error" showIcon message={error} role="alert" />}
        <form ref={form} key={registering ? "register" : "login"} className="auth-form" onSubmit={submit}>
          <label htmlFor="auth-username">用户名</label>
          <Input id="auth-username" name="username" defaultValue={prefillLocalLogin ? "admin" : ""} autoComplete="username" placeholder="输入用户名" required minLength={3} maxLength={32} pattern="[A-Za-z][A-Za-z0-9._-]{2,31}" title="3–32 个字符，以英文字母开头，可使用字母、数字、点、下划线和短横线。" disabled={busy} autoFocus />
          {registering && <>
            <label htmlFor="auth-display-name">显示名称 <span>选填</span></label>
            <Input id="auth-display-name" name="displayName" autoComplete="nickname" placeholder="你希望如何被称呼" maxLength={80} disabled={busy} />
          </>}
          <label htmlFor="auth-password">密码</label>
          <Input.Password id="auth-password" name="password" defaultValue={prefillLocalLogin ? "Abc123" : ""} autoComplete={registering ? "new-password" : "current-password"} placeholder={registering ? "至少 6 个字符" : "输入密码"} required minLength={registering ? MIN_PASSWORD_LENGTH : undefined} maxLength={PASSWORD_INPUT_LIMIT} disabled={busy} />
          {registering && <>
            <label htmlFor="auth-confirm-password">确认密码</label>
            <Input.Password id="auth-confirm-password" name="confirmPassword" autoComplete="new-password" placeholder="再次输入密码" required minLength={MIN_PASSWORD_LENGTH} maxLength={PASSWORD_INPUT_LIMIT} disabled={busy} />
          </>}
          <UiButton id="auth-submit" className="auth-submit" size="large" loading={busy} disabled={!canSubmit} onPress={() => form.current?.requestSubmit()}>{registering ? "创建账号并进入" : "登录"}</UiButton>
          <button type="submit" hidden tabIndex={-1} aria-hidden="true" />
          <AuthStatus />
        </form>
        {registrationEnabled === true && <p className="auth-switch">{registering ? "已有账号？" : "还没有账号？"}<Link id="auth-switch-mode" to={"/login?" + modeQuery} onClick={() => setError("")}>{registering ? "返回登录" : "创建账号"}</Link></p>}
        {registrationEnabled === false && <p className="auth-switch">账号由管理员开通，请使用已分配的账号登录。</p>}
        <p className="auth-privacy">对话和会话附件按账号隔离。</p>
      </section>
      <span className="auth-page-caption" aria-hidden="true">A space for focused work.</span>
    </main>
  );
}
