import { userPreferenceKey } from "@/auth/session-cache";

const conversationKey = 'assistant-conversation';
const previousConversationKey = 'loop-legal-conversation';

const bookmarksKey = (conversationId: string) => 'assistant-bookmarks:' + conversationId;
const previousBookmarksKey = (conversationId: string) => 'loop-legal-bookmarks:' + conversationId;

function readPreference(key: string, previousKey: string) {
  try {
    return localStorage.getItem(userPreferenceKey(key)) ?? localStorage.getItem(userPreferenceKey(previousKey));
  } catch {
    return null;
  }
}

function writePreference(key: string, previousKey: string, value: string | null) {
  try {
    if (value === null) {
      localStorage.removeItem(userPreferenceKey(key));
    } else {
      localStorage.setItem(userPreferenceKey(key), value);
    }
    // Remove the old value after its replacement has been saved.
    localStorage.removeItem(userPreferenceKey(previousKey));
  } catch {
    // Browser storage is optional for chat.
  }
}

export function readConversationPreference() {
  return readPreference(conversationKey, previousConversationKey);
}

export function writeConversationPreference(id: string | null) {
  writePreference(conversationKey, previousConversationKey, id);
}

export function readBookmarks(conversationId?: string): Set<string> {
  if (!conversationId) return new Set();
  try {
    const value: unknown = JSON.parse(readPreference(bookmarksKey(conversationId), previousBookmarksKey(conversationId)) ?? '[]');
    return new Set(Array.isArray(value) ? value.filter((key): key is string => typeof key === 'string') : []);
  } catch {
    return new Set();
  }
}

export function writeBookmarks(conversationId: string, bookmarks: Set<string> | null) {
  const value = bookmarks === null ? null : JSON.stringify([...bookmarks]);
  writePreference(bookmarksKey(conversationId), previousBookmarksKey(conversationId), value);
}
