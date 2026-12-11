import type { PropsWithChildren } from 'react';
import '../assets/styles/operations-base.css';
import '../assets/styles/pages/assistant.css';
import '../assets/styles/operations-shell.css';

export default function AssistantLayout({ children }: PropsWithChildren) {
  return <div className="assistant-workspace">{children}</div>;
}
