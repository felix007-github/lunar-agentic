import { DeleteOutlined, DownloadOutlined, EditOutlined, EllipsisOutlined, EyeOutlined, FileSearchOutlined, MessageOutlined } from "@ant-design/icons";
import { Dropdown, Tooltip, type MenuProps } from "antd";
import { useRef, useState } from "react";
import type { LibraryItem } from "@/types/library";
import { LibraryActionButton } from "./LibraryActionButton";

type Props = Readonly<{
  item: LibraryItem;
  onAsk: () => void;
  onDownload: () => void;
  onOpen: () => void;
  onRename: () => void;
  onDelete: () => void;
}>;

export function LibraryItemActions({ item, onAsk, onDownload, onOpen, onRename, onDelete }: Props) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLSpanElement>(null);
  const menuId = "library-actions-" + item.id;
  const isPdf = item.fileType === "application/pdf";
  const openLabel = isPdf ? "预览" : item.canEdit ? "编辑文档" : "人工审核";
  const openIcon = isPdf ? <EyeOutlined /> : item.canEdit ? <EditOutlined /> : <FileSearchOutlined />;
  const canRename = item.canRename === true;
  const items: MenuProps["items"] = [];
  if (canRename) items.push({ key: "rename", label: "重命名", icon: <EditOutlined /> });
  items.push({ key: "download", label: "下载", icon: <DownloadOutlined /> });
  if (item.canDelete) items.push(
    { type: "divider" },
    { key: "delete", label: "删除资料", icon: <DeleteOutlined />, danger: true },
  );

  function close() {
    setOpen(false);
    trigger.current?.querySelector<HTMLElement>("wt-button")?.focus({ preventScroll: true });
  }

  return <div className="library-record-actions">
    <Tooltip title={openLabel} trigger={["hover", "focus"]}>
      <span className="library-action-tooltip">
        <LibraryActionButton label={openLabel} icon={openIcon} onPress={onOpen} />
      </span>
    </Tooltip>
    <Tooltip title="问这份资料" trigger={["hover", "focus"]}>
      <span className="library-action-tooltip">
        <LibraryActionButton label="问这份资料" icon={<MessageOutlined />} onPress={onAsk} />
      </span>
    </Tooltip>
    <Dropdown open={open} onOpenChange={setOpen} trigger={["click"]} autoFocus destroyOnHidden
      placement="bottomRight" overlayClassName="library-row-dropdown"
      menu={{ id: menuId, "aria-label": "资料操作", selectable: false, items,
        onClick: ({ key }) => {
          close();
          if (key === "download") onDownload();
          else if (key === "rename" && canRename) onRename();
          else if (key === "delete" && item.canDelete) onDelete();
        },
        onKeyDown: event => {
          if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
          if (event.key === "Tab") setOpen(false);
        },
      }}>
      <span ref={trigger} className="library-action-menu-trigger" onKeyDown={event => {
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
      }}>
        <LibraryActionButton label="更多操作" icon={<EllipsisOutlined />}
          menuId={menuId} expanded={open} onPress={() => setOpen(true)} />
      </span>
    </Dropdown>
  </div>;
}
