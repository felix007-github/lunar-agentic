import type { PropsWithChildren } from 'react';
import '../assets/styles/operations-base.css';
import '../assets/styles/pages/search.css';
import '../assets/styles/operations-shell.css';

export default function OperationsLayout({ children }: PropsWithChildren) {
  return <div className="assistant-workspace">{children}</div>;
}
