import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Alert, Dropdown, Input, Modal } from 'antd';
import { DeleteOutlined, EditOutlined, MessageOutlined } from '@ant-design/icons';
import { errorText } from '../../services/operations-api';
import type { ChatState } from '../../types/search';

type Chat = ChatState['conversations'][number];
type Dialog = { chat: Chat; kind: 'rename' | 'delete' };
type Props = {
  conversations: Chat[];
  currentId: string | null;
  busy: boolean;
  onSelect: (id: string) => void;
  onRename: (id: string, title: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
};

export function ConversationList({ conversations, currentId, busy, onSelect, onRename, onDelete }: Props) {
  const [menuId, setMenuId] = useState<string>();
  const [dialog, setDialog] = useState<Dialog>();
  const [dialogOpen, setDialogOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [pending, setPending] = useState(false);
  const [error, setError] = useState('');
  const selectNameOnFocus = useRef(false);
  const trigger = useRef<HTMLElement | null>(null);
  const deleting = dialog?.kind === 'delete';

  function restoreFocus() {
    const target = trigger.current?.isConnected ? trigger.current : document.getElementById('new-chat');
    target?.focus({ preventScroll: true });
  }

  function openDialog(chat: Chat, kind: Dialog['kind']) {
    if (busy) return;
    setMenuId(undefined);
    selectNameOnFocus.current = kind === 'rename';
    setDialog({ chat, kind });
    setDialogOpen(true);
    setTitle(chat.title);
    setError('');
  }

  async function submit() {
    if (!dialog || pending || busy || (!deleting && !title.trim())) return;
    setPending(true);
    setError('');
    try {
      if (deleting) await onDelete(dialog.chat.id);
      else await onRename(dialog.chat.id, title.trim());
      setDialogOpen(false);
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setPending(false);
    }
  }

  return <>
    <nav id="conversations" aria-label="会话列表">{conversations.map(chat =>
      <Dropdown
        key={chat.id}
        trigger={['contextMenu']}
        open={menuId === chat.id}
        disabled={busy || pending}
        autoFocus
        autoAdjustOverflow
        destroyOnHidden
        overlayClassName="search-conversation-dropdown"
        onOpenChange={open => setMenuId(current => open ? chat.id : current === chat.id ? undefined : current)}
        menu={{
          id: 'conversation-context-menu-' + chat.id,
          'aria-label': '对话操作',
          selectable: false,
          items: [
            { key: 'rename', icon: <EditOutlined />, label: '重命名' },
            { key: 'delete', icon: <DeleteOutlined />, label: '删除', danger: true },
          ],
          onClick: ({ key }) => openDialog(chat, key === 'delete' ? 'delete' : 'rename'),
          onKeyDown: event => {
            if (event.key === 'Escape') {
              event.preventDefault(); event.stopPropagation(); setMenuId(undefined); restoreFocus();
            }
            if (event.key === 'Tab') setMenuId(undefined);
          },
        }}
      >
        <Link
          className={'conversation' + (chat.id === currentId ? ' selected' : '')}
          to={'/assistant?conversation=' + encodeURIComponent(chat.id)}
          aria-current={chat.id === currentId ? 'page' : undefined}
          aria-disabled={busy}
          aria-haspopup="menu"
          aria-expanded={menuId === chat.id}
          aria-controls={menuId === chat.id ? 'conversation-context-menu-' + chat.id : undefined}
          tabIndex={busy ? -1 : undefined}
          data-conversation={chat.id}
          title={chat.title}
          onContextMenu={event => {
            event.preventDefault();
            trigger.current = event.currentTarget;
            event.currentTarget.focus({ preventScroll: true });
          }}
          onKeyDown={event => {
            if (event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) return;
            event.preventDefault();
            const rect = event.currentTarget.getBoundingClientRect();
            event.currentTarget.dispatchEvent(new MouseEvent('contextmenu', {
              bubbles: true, cancelable: true, clientX: rect.left + 12, clientY: rect.bottom,
            }));
          }}
          onClick={event => {
            if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            if (busy) return;
            setMenuId(undefined);
            onSelect(chat.id);
          }}
        >{chat.title}</Link>
      </Dropdown>
    )}</nav>
    <Modal
      open={dialogOpen}
      centered
      width={440}
      className="search-conversation-modal"
      title={<span className={'conversation-modal-title' + (deleting ? ' is-danger' : '')}>
        <span className="conversation-modal-icon">{deleting ? <DeleteOutlined /> : <EditOutlined />}</span>
        {deleting ? '删除对话' : '重命名对话'}
      </span>}
      okText={deleting ? '删除对话' : '保存名称'}
      cancelText="取消"
      okButtonProps={{ id: 'conversation-dialog-submit', danger: deleting, disabled: busy || (!deleting && !title.trim()) }}
      cancelButtonProps={{ id: 'conversation-dialog-cancel', disabled: pending }}
      confirmLoading={pending}
      closable={!pending}
      maskClosable={!pending}
      keyboard={!pending}
      destroyOnHidden
      focusTriggerAfterClose={false}
      onOk={() => void submit()}
      onCancel={() => { if (!pending) setDialogOpen(false); }}
      afterClose={() => { if (!dialogOpen) { setDialog(undefined); restoreFocus(); } }}
    >
      {deleting ? <>
        <div className="conversation-delete-target"><MessageOutlined /><span>{dialog?.chat.title}</span></div>
        <p className="conversation-modal-description">对话消息与执行记录将无法恢复，已上传的文件仍会保留。</p>
      </> : <>
        <p className="conversation-modal-description">设置一个容易识别的名称，方便下次继续。</p>
        <label className="conversation-name-label" htmlFor="conversation-name">对话名称</label>
        <Input
          autoFocus
          id="conversation-name"
          value={title}
          maxLength={100}
          showCount
          size="large"
          disabled={pending}
          status={error ? 'error' : undefined}
          placeholder="请输入对话名称"
          onChange={event => setTitle(event.target.value)}
          onFocus={event => {
            if (selectNameOnFocus.current) event.target.select();
            selectNameOnFocus.current = false;
          }}
          onPressEnter={event => {
            if (!event.nativeEvent.isComposing) { event.preventDefault(); void submit(); }
          }}
        />
      </>}
      {error && <Alert className="conversation-dialog-error" type="error" message={error} showIcon role="alert" />}
    </Modal>
  </>;
}
