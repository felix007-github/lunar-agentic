import type { Message } from '../types/search';

export type MessageNavigationEntry = {
  key: string;
  messageIndex: number;
  title: string;
  preview: string;
  pending: boolean;
  filename?: string;
};

export const chatBookmarksKey = (conversationId: string) => 'loop-legal-bookmarks:' + conversationId;

function excerpt(text: string, length: number) {
  return text.slice(0, 1600)
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/<[^>]*>/g, '')
    .replace(/[`*_#>~]/g, '')
    .replace(/\s+/g, ' ').trim().slice(0, length);
}

/** One location per question, including its file result or streamed response. */
export function messageNavigationEntries(messages: Message[]): MessageNavigationEntry[] {
  const groups: { message: Message; index: number; answers: Message[] }[] = [];
  for (const [index, message] of messages.entries()) {
    if (message.role === 'user' || !groups.length) groups.push({ message, index, answers: [] });
    if (message.role !== 'user') groups.at(-1)!.answers.push(message);
  }
  return groups.map(({ message, index, answers }) => {
    const requestId = answers.find(answer => answer.requestId)?.requestId;
    const filename = message.citationFilename;
    const key = message.citationDocumentId ? 'file:' + message.citationDocumentId
      : requestId ? 'request:' + requestId : message.id || 'message:' + index;
    const pending = answers.some(answer => answer.status === 'pending' || answer.status === 'streaming');
    const answer = answers.find(item => item.content.trim());
    return {
      key, messageIndex: index, filename, pending,
      title: filename || excerpt(message.content, 100) || '助手回复',
      preview: answer ? excerpt(answer.content, 180) : pending ? '正在回复…' : '暂无回复',
    };
  });
}
