import type { FastifyReply, FastifyRequest } from "fastify";

export type RequestAbortLifecycle = {
  signal: AbortSignal;
  dispose(): void;
};

export function bindRequestAbort(
  request: FastifyRequest,
  reply?: FastifyReply,
): RequestAbortLifecycle {
  const controller = new AbortController();
  const abort = () => controller.abort();
  const abortOnUnfinishedReply = () => {
    if (!reply?.raw.writableEnded) controller.abort();
  };

  request.raw.once("aborted", abort);
  reply?.raw.once("close", abortOnUnfinishedReply);

  return {
    signal: controller.signal,
    dispose() {
      request.raw.removeListener("aborted", abort);
      reply?.raw.removeListener("close", abortOnUnfinishedReply);
    },
  };
}
