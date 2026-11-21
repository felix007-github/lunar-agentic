type PageLoadingProps = Readonly<{
  text?: string;
  startup?: boolean;
}>;

export default function PageLoading({
  text = "Loading page, please wait...",
  startup = false,
}: PageLoadingProps) {
  return (
    <div
      id={startup ? "lunar-agent-startup" : undefined}
      className="app-startup"
      role="status"
      aria-live="polite"
      aria-busy="true"
    >
      <div className="app-startup__spinner" aria-hidden="true">
        <div className="app-startup__orbit"><span /></div>
        <div className="app-startup__orbit app-startup__orbit--two"><span /></div>
        <div className="app-startup__core" />
      </div>
      <p className="app-startup__message">{text}</p>
      {startup ? <a className="app-startup__retry" href="" hidden>Reload</a> : null}
    </div>
  );
}
