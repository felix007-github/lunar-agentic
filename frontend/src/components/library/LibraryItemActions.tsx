import { DeleteOutlined, DownloadOutlined, EditOutlined, EllipsisOutlined, FileSearchOutlined } from "@ant-design/icons";
import { Dropdown, Tooltip, type MenuProps } from "antd";
import { useRef, useState } from "react";
import type { LibraryItem } from "@/types/library";
import { LibraryActionButton } from "./LibraryActionButton";

type Props = Readonly<{
  item: LibraryItem;
  onDownload: () => void;
  onReview: () => void;
  onRename: () => void;
  onDelete: () => void;
  onDeleteReview: () => void;
}>;

export function LibraryItemActions({ item, onDownload, onReview, onRename, onDelete, onDeleteReview }: Props) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLSpanElement>(null);
  const menuId = "library-actions-" + item.id;
  const reviewLabel = item.canEdit ? "编辑文档" : "人工审核";
  const canRename = item.canRename === true;
  const canDeleteReview = item.canDeleteReview === true;
  const items: MenuProps["items"] = [];
  if (canRename) items.push({ key: "rename", label: "重命名", icon: <EditOutlined /> });
  if (items.length && (item.canDelete || canDeleteReview)) items.push({ type: "divider" });
  if (item.canDelete) items.push({ key: "delete", label: "删除资料", icon: <DeleteOutlined />, danger: true });
  if (canDeleteReview) items.push({ key: "delete-review", label: "删除审阅案例", icon: <DeleteOutlined />, danger: true });
  const canManage = items.length > 0;

  function close() {
    setOpen(false);
    trigger.current?.querySelector<HTMLElement>("wt-button")?.focus({ preventScroll: true });
  }

  const moreButton = <LibraryActionButton label="更多操作" icon={<EllipsisOutlined />}
    disabled={!canManage} menuId={canManage ? menuId : undefined}
    expanded={canManage ? open : undefined} onPress={() => setOpen(true)} />;

  return <div className="library-record-actions">
    <Tooltip title={reviewLabel} trigger={["hover", "focus"]}>
      <span className="library-action-tooltip">
        <LibraryActionButton label={reviewLabel} icon={item.canEdit ? <EditOutlined /> : <FileSearchOutlined />} onPress={onReview} />
      </span>
    </Tooltip>
    <LibraryActionButton label="下载" icon={<DownloadOutlined />} onPress={onDownload} />
    {canManage ? <Dropdown open={open} onOpenChange={setOpen} trigger={["click"]} autoFocus destroyOnHidden
      placement="bottomRight" overlayClassName="library-row-dropdown"
      menu={{ id: menuId, "aria-label": "资料操作", selectable: false, items,
        onClick: ({ key }) => {
          close();
          if (key === "rename" && canRename) onRename();
          else if (key === "delete" && item.canDelete) onDelete();
          else if (key === "delete-review" && canDeleteReview) onDeleteReview();
        },
        onKeyDown: event => {
          if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
          if (event.key === "Tab") setOpen(false);
        },
      }}>
      <span ref={trigger} className="library-action-menu-trigger" onKeyDown={event => {
        if (event.key === "Escape") { event.preventDefault(); event.stopPropagation(); close(); }
      }}>
        {moreButton}
      </span>
    </Dropdown> : moreButton}
  </div>;
}
