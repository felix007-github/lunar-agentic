let owner: string | null = null;

const privatePreference = (key: string) =>
  key === "assistant-conversation" || key === "loop-legal-conversation" ||
  key.startsWith("assistant-bookmarks:") || key.startsWith("loop-legal-bookmarks:");

const userConversationQuery = (key: string) =>
  key.endsWith(":assistant-conversation") || key.endsWith(":loop-legal-conversation");

export function userPreferenceKey(key: string) {
  return owner ? `lunar-user:${owner}:${key}` : `lunar-anonymous:${key}`;
}

export function selectSessionCacheOwner(id: string | null) {
  try {
    for (let index = localStorage.length - 1; index >= 0; index -= 1) {
      const key = localStorage.key(index);
      const oldOwnerQuery = key && userConversationQuery(key) && key.startsWith("lunar-user:") &&
        (!id || (owner !== id && owner && key.startsWith(`lunar-user:${owner}:`)));
      if (key && (privatePreference(key) || oldOwnerQuery)) {
        localStorage.removeItem(key);
      }
    }
  } catch {
    // Storage is optional. Authentication never depends on it.
  }
  owner = id;
}
