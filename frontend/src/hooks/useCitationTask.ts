import { useCallback, useEffect, useRef, useState } from "react";
import { citationsApi } from "../services/citations-api";
import { errorText } from "../services/operations-api";
import type { CitationDocument } from "../types/citations";

/** History reads only fetch saved state. Analysis always starts with an explicit action. */
export function useCitationTask(id: string, uploading: boolean) {
  const [document, setDocument] = useState<CitationDocument>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const operation = useRef(false);
  const lifetime = useRef<AbortController | undefined>(undefined);
  const apply = useCallback((next: CitationDocument) => {
    setDocument((current) =>
      !current || next.revision >= current.revision ? next : current
    );
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const next = await citationsApi.get(id, controller.signal);
        if (controller.signal.aborted) return;
        apply(next);
        setError("");
        if (next.analysisStatus === "running" || uploading)
          timer = setTimeout(() => void load(), 1500);
      } catch (failure) {
        if (!controller.signal.aborted) setError(errorText(failure));
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [id, uploading, apply]);

  async function work(
    run: (
      current: CitationDocument,
      signal: AbortSignal
    ) => Promise<CitationDocument>
  ) {
    if (!document || operation.current || !lifetime.current) return false;
    const signal = lifetime.current.signal;
    operation.current = true;
    setBusy(true);
    setError("");
    try {
      const next = await run(document, signal);
      if (!signal.aborted) apply(next);
      return true;
    } catch (failure) {
      if (!signal.aborted) {
        setError(errorText(failure));
        try {
          apply(await citationsApi.get(id, signal));
        } catch {
          /* Keep the saved view. */
        }
      }
      return false;
    } finally {
      operation.current = false;
      if (!signal.aborted) setBusy(false);
    }
  }
  return {
    document,
    error,
    busy: busy || uploading || document?.analysisStatus === "running",
    analyze: () =>
      work((current, signal) =>
        citationsApi.analyze(id, current.revision, signal)
      ),
  };
}
