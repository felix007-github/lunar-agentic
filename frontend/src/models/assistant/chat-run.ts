export function readChatRunId(value: unknown): string | undefined {
  return typeof value === "string" && value.length > 0 && value.length <= 200 &&
    value.trim() === value && !Array.from(value).some((character) => {
      const code = character.charCodeAt(0);
      return code < 32 || code === 127;
    })
    ? value : undefined;
}

export function studioRunUrl(runId: string): string {
  return `/flows?${new URLSearchParams({ view: "runs", application: "studio", task: runId })}`;
}
