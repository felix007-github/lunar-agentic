import { useEffect, useState } from 'react';
import type { RefObject } from 'react';
import { Button, Popover } from 'antd';
import { BookFilled, BookOutlined } from '@ant-design/icons';
import { chatBookmarksKey } from '../../models/message-navigation';
import type { MessageNavigationEntry } from '../../models/message-navigation';
import '../../assets/styles/pages/message-navigation.css';

type Props = {
  conversationId?: string;
  entries: MessageNavigationEntry[];
  scrollRef: RefObject<HTMLDivElement | null>;
  onNavigate: () => void;
};

function readBookmarks(id?: string): Set<string> {
  try {
    const value: unknown = id ? JSON.parse(localStorage.getItem(chatBookmarksKey(id)) || '[]') : [];
    return new Set(Array.isArray(value) ? value.filter((key): key is string => typeof key === 'string') : []);
  } catch { return new Set(); }
}

export function MessageNavigator({ conversationId, entries, scrollRef, onNavigate }: Props) {
  const [active, setActive] = useState<string>();
  const [preview, setPreview] = useState<string>();
  const [bookmarks, setBookmarks] = useState(() => readBookmarks(conversationId));
  const locations = entries.map(entry => entry.key + '@' + entry.messageIndex).join('|');

  useEffect(() => {
    if (!conversationId) return;
    try { localStorage.setItem(chatBookmarksKey(conversationId), JSON.stringify([...bookmarks])); }
    catch { /* Keep navigation and in-memory bookmarks usable when storage is unavailable. */ }
  }, [bookmarks, conversationId]);

  useEffect(() => {
    const root = scrollRef.current;
    if (!root) return;
    let frame = 0;
    const update = () => {
      frame = 0;
      const anchors = [...root.querySelectorAll<HTMLElement>('[data-navigation-key]')];
      const line = root.getBoundingClientRect().top + Math.min(80, root.clientHeight * 0.2);
      let current: HTMLElement | undefined = anchors[0];
      for (const anchor of anchors) {
        if (anchor.getBoundingClientRect().top > line) break;
        current = anchor;
      }
      if (root.scrollHeight > root.clientHeight + 2 && root.scrollTop + root.clientHeight >= root.scrollHeight - 2) {
        current = anchors.at(-1);
      }
      const key = current?.dataset.navigationKey;
      setActive(previous => previous === key ? previous : key);
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(update); };
    const observer = new ResizeObserver(schedule);
    observer.observe(root);
    const messages = root.querySelector('#messages');
    if (messages) observer.observe(messages);
    root.addEventListener('scroll', schedule, { passive: true });
    schedule();
    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      root.removeEventListener('scroll', schedule);
    };
  }, [locations, scrollRef]);

  function jump(entry: MessageNavigationEntry) {
    const root = scrollRef.current;
    const target = root?.querySelector<HTMLElement>(`[data-message-index="${entry.messageIndex}"]`);
    if (!root || !target) return;
    onNavigate();
    root.scrollTo({ top: root.scrollTop + target.getBoundingClientRect().top - root.getBoundingClientRect().top - 16, behavior: 'auto' });
    setActive(entry.key);
  }

  function toggleBookmark(key: string) {
    setBookmarks(current => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  if (entries.length < 2) return null;
  const activeKey = active ?? entries.at(-1)?.key;
  return <nav className="chat-message-navigator" aria-label="对话位置导航" aria-describedby="chat-navigation-help" style={{ height: Math.max(48, Math.min(480, entries.length * 14)) }}>
    <p id="chat-navigation-help" className="sr-only">上下方向键切换刻度，回车跳转，B 收藏或取消收藏。</p>
    <ol>{entries.map((entry, index) => {
      const bookmarked = bookmarks.has(entry.key);
      return <li key={entry.key}>
        <Popover
          open={preview === entry.key}
          onOpenChange={open => setPreview(current => open ? entry.key : current === entry.key ? undefined : current)}
          placement="right"
          trigger={['hover', 'focus']}
          mouseEnterDelay={0.08}
          mouseLeaveDelay={0.15}
          arrow={false}
          autoAdjustOverflow
          classNames={{ root: 'chat-navigation-preview' }}
          content={<div className="chat-navigation-preview-card">
            <div className="chat-navigation-preview-heading">
              <Button type="text" className="chat-navigation-preview-title" onClick={() => jump(entry)}>{entry.title}</Button>
              <Button
                type="text"
                size="small"
                className={bookmarked ? 'chat-navigation-bookmark is-bookmarked' : 'chat-navigation-bookmark'}
                icon={bookmarked ? <BookFilled /> : <BookOutlined />}
                aria-label={bookmarked ? '取消收藏此位置' : '收藏此位置'}
                aria-pressed={bookmarked}
                onClick={() => toggleBookmark(entry.key)}
              />
            </div>
            <p className="chat-navigation-preview-excerpt">{entry.preview}</p>
            <span className="chat-navigation-preview-meta">第 {index + 1} 轮{entry.filename ? ' · HTML 文件' : ''}{entry.pending ? ' · 生成中' : ''}</span>
          </div>}
        >
          <button
            type="button"
            className="chat-navigation-tick"
            data-turn-index={index}
            data-bookmarked={bookmarked || undefined}
            aria-label={`第 ${index + 1} 轮：${entry.title}${bookmarked ? '，已收藏' : ''}`}
            aria-current={entry.key === activeKey ? 'location' : undefined}
            aria-controls={'chat-message-' + entry.messageIndex}
            aria-keyshortcuts="B"
            tabIndex={entry.key === activeKey ? 0 : -1}
            onClick={() => jump(entry)}
            onKeyDown={event => {
              if (event.nativeEvent.isComposing) return;
              const next = event.key === 'ArrowDown' ? Math.min(index + 1, entries.length - 1)
                : event.key === 'ArrowUp' ? Math.max(index - 1, 0)
                : event.key === 'Home' ? 0 : event.key === 'End' ? entries.length - 1 : undefined;
              if (next !== undefined) {
                event.preventDefault();
                event.currentTarget.closest('ol')?.querySelector<HTMLButtonElement>(`[data-turn-index="${next}"]`)?.focus();
              }
              if (event.key.toLowerCase() === 'b' && !event.ctrlKey && !event.metaKey && !event.altKey) {
                event.preventDefault(); toggleBookmark(entry.key);
              }
              if (event.key === 'Escape') { event.stopPropagation(); setPreview(undefined); }
            }}
          ><span className={'chat-navigation-line' + (index % 5 === 0 ? ' is-major' : '')} aria-hidden="true" /></button>
        </Popover>
      </li>;
    })}</ol>
  </nav>;
}
