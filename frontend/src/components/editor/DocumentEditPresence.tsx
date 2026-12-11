import { LoadingOutlined } from "@ant-design/icons";
import { Avatar, Tooltip } from "antd";
import { UiButton } from "../common/UiButton";
import "./edit-presence.scss";

type DocumentEditPresenceProps = Readonly<{
  editor?: { displayName: string } | null;
  state: "checking" | "editing" | "locked" | "unavailable" | "viewing";
  onRetry?: () => void;
}>;

export function DocumentEditPresence({ editor, state, onRetry }: DocumentEditPresenceProps) {
  if (state === "editing") return null;

  const name = editor?.displayName.trim();
  const locked = state === "locked";
  const showEditor = locked && Boolean(name);
  const labels = {
    checking: "正在确认编辑权限…",
    locked: "正在编辑 · 只读",
    unavailable: "无法确认编辑权限 · 只读",
    viewing: "只读",
  };
  const label = locked && !name ? "他人正在编辑 · 只读" : labels[state];
  const title = showEditor ? `${name} ${label}` : label;

  return (
    <div className="document-edit-presence">
      <Tooltip title={title} placement="bottom" trigger={["hover", "focus"]}>
        <span className={`document-edit-presence__status document-edit-presence__status--${state}`}
          role="status" tabIndex={showEditor ? 0 : undefined} aria-label={title}>
          {state === "checking" && <LoadingOutlined aria-hidden="true" />}
          {showEditor && (
            <Avatar size={24} className="document-edit-presence__avatar" aria-hidden="true">
              {Array.from(name ?? "")[0]?.toUpperCase()}
            </Avatar>
          )}
          {showEditor && <span className="document-edit-presence__name">{name}</span>}
          <span>{label}</span>
        </span>
      </Tooltip>
      {state === "unavailable" && onRetry && <UiButton plain size="min" onPress={onRetry}>重试</UiButton>}
    </div>
  );
}
