import { LoadingOutlined, ReloadOutlined, UserOutlined } from "@ant-design/icons";
import { Alert, Avatar, Button, Spin } from "antd";
import { UiButton } from "@/components/common/UiButton";
import { useAuth } from "./useAuth";

export function AuthStatus({ placement = "inline" }: Readonly<{ placement?: "inline" | "account" }>) {
  const auth = useAuth();
  const retry = () => { void auth.refresh(); };
  if (auth.phase === "loading") {
    if (placement === "account") {
      return <div className="account-auth-status" role="status" aria-label="正在确认登录状态">
        <Avatar size={28} aria-hidden="true" icon={<UserOutlined />} />
        <LoadingOutlined className="account-auth-spinner" spin aria-hidden="true" />
      </div>;
    }
    return <div className="auth-status auth-status--checking" role="status">
      <Spin size="small" delay={200} aria-hidden="true" />
      <span>正在确认登录状态…</span>
    </div>;
  }

  if (auth.phase === "error") {
    if (placement === "account") {
      return <Button className="account-menu-trigger" type="text" aria-label="重新连接"
        title={auth.error} onClick={retry}>
        <Avatar size={28} aria-hidden="true" icon={<ReloadOutlined />} />
        <span className="account-menu-identity">重新连接<small>暂时无法连接</small></span>
      </Button>;
    }
    return <Alert className="auth-status" type="error" showIcon message="暂时无法连接" description={auth.error}
      action={<UiButton plain onPress={retry}>重新连接</UiButton>} />;
  }

  return null;
}
