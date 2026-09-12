import type { FastifyInstance } from "fastify";
import {
  retrievalIndexBatchRequestSchema,
  retrievalIndexCommitRequestSchema,
  retrievalIndexRequestSchema,
  retrievalIndexStartRequestSchema,
  retrievalSearchRequestSchema,
} from "../../protocol/hybrid-retrieval.js";
import { RetrievalIndexUploadManager } from "../../retrieval/index-upload-manager.js";
import {
  RetrievalIndexNotFoundError,
  RetrievalUnavailableError,
  RetrievalUploadConflictError,
  RetrievalUploadNotFoundError,
  type RetrievalService,
} from "../../retrieval/types.js";
import { bindRequestAbort } from "../request-lifecycle.js";
import { validationIssues } from "../validation.js";

type RetrievalRouteOptions = {
  retrieval: RetrievalService;
  corsOrigins: readonly string[];
};

export function registerRetrievalRoutes(
  app: FastifyInstance,
  options: RetrievalRouteOptions,
) {
  const retrieval = options.retrieval;
  const retrievalUploads = new RetrievalIndexUploadManager(retrieval);

  app.post("/api/ai-editor/retrieval/index", async (request, reply) => {
    const parsedRequest = retrievalIndexRequestSchema.safeParse(request.body);
    if (!parsedRequest.success) {
      return reply.code(400).send({
        error: {
          code: "invalid-retrieval-request",
          message: "The retrieval index request is invalid.",
          issues: validationIssues(parsedRequest.error),
        },
      });
    }
    const lifecycle = bindRequestAbort(request);
    try {
      return reply.send(
        await retrieval.index(parsedRequest.data, lifecycle.signal),
      );
    } catch (error) {
      if (error instanceof RetrievalUnavailableError) {
        return reply.code(503).send({
          error: { code: "retrieval-unavailable", message: error.message },
        });
      }
      request.log.error({ error }, "Retrieval indexing failed");
      return reply.code(502).send({
        error: {
          code: "retrieval-index-failed",
          message: "The document retrieval index could not be created.",
        },
      });
    } finally {
      lifecycle.dispose();
    }
  });

  app.post("/api/ai-editor/retrieval/index/start", async (request, reply) => {
    const parsedRequest = retrievalIndexStartRequestSchema.safeParse(
      request.body,
    );
    if (!parsedRequest.success) {
      return reply.code(400).send({
        error: {
          code: "invalid-retrieval-request",
          message: "The retrieval index start request is invalid.",
          issues: validationIssues(parsedRequest.error),
        },
      });
    }
    try {
      return reply.send(retrievalUploads.start(parsedRequest.data));
    } catch (error) {
      if (error instanceof RetrievalUnavailableError) {
        return reply.code(503).send({
          error: { code: "retrieval-unavailable", message: error.message },
        });
      }
      throw error;
    }
  });

  app.post(
    "/api/ai-editor/retrieval/index/:uploadId/batch",
    async (request, reply) => {
      const uploadId = (request.params as { uploadId?: unknown }).uploadId;
      const parsedRequest = retrievalIndexBatchRequestSchema.safeParse(
        request.body,
      );
      if (typeof uploadId !== "string" || !parsedRequest.success) {
        return reply.code(400).send({
          error: {
            code: "invalid-retrieval-request",
            message: "The retrieval index batch request is invalid.",
            ...(parsedRequest.success
              ? {}
              : { issues: validationIssues(parsedRequest.error) }),
          },
        });
      }
      try {
        return reply.send(
          retrievalUploads.append(uploadId, parsedRequest.data),
        );
      } catch (error) {
        if (error instanceof RetrievalUploadNotFoundError) {
          return reply.code(404).send({
            error: {
              code: "retrieval-upload-not-found",
              message: error.message,
            },
          });
        }
        if (error instanceof RetrievalUploadConflictError) {
          return reply.code(409).send({
            error: {
              code: "retrieval-upload-conflict",
              message: error.message,
            },
          });
        }
        throw error;
      }
    },
  );

  app.post(
    "/api/ai-editor/retrieval/index/:uploadId/commit",
    async (request, reply) => {
      const uploadId = (request.params as { uploadId?: unknown }).uploadId;
      const parsedRequest = retrievalIndexCommitRequestSchema.safeParse(
        request.body,
      );
      if (typeof uploadId !== "string" || !parsedRequest.success) {
        return reply.code(400).send({
          error: {
            code: "invalid-retrieval-request",
            message: "The retrieval index commit request is invalid.",
            ...(parsedRequest.success
              ? {}
              : { issues: validationIssues(parsedRequest.error) }),
          },
        });
      }
      const lifecycle = bindRequestAbort(request);
      try {
        return reply.send(
          await retrievalUploads.commit(uploadId, lifecycle.signal),
        );
      } catch (error) {
        if (error instanceof RetrievalUploadNotFoundError) {
          return reply.code(404).send({
            error: {
              code: "retrieval-upload-not-found",
              message: error.message,
            },
          });
        }
        if (error instanceof RetrievalUploadConflictError) {
          return reply.code(409).send({
            error: {
              code: "retrieval-upload-conflict",
              message: error.message,
            },
          });
        }
        if (error instanceof RetrievalUnavailableError) {
          return reply.code(503).send({
            error: { code: "retrieval-unavailable", message: error.message },
          });
        }
        request.log.error({ error }, "Batched retrieval indexing failed");
        return reply.code(502).send({
          error: {
            code: "retrieval-index-failed",
            message: "The document retrieval index could not be created.",
          },
        });
      } finally {
        lifecycle.dispose();
      }
    },
  );

  app.get(
    "/api/ai-editor/retrieval/index/:uploadId/events",
    async (request, reply) => {
      const uploadId = (request.params as { uploadId?: unknown }).uploadId;
      if (typeof uploadId !== "string") {
        return reply.code(400).send({
          error: {
            code: "invalid-retrieval-request",
            message: "The retrieval upload ID is invalid.",
          },
        });
      }

      const origin = request.headers.origin;
      if (origin && options.corsOrigins.includes(origin)) {
        reply.raw.setHeader("Access-Control-Allow-Origin", origin);
        reply.raw.setHeader("Vary", "Origin");
      }
      reply.raw.setHeader("Content-Type", "text/event-stream; charset=utf-8");
      reply.raw.setHeader("Cache-Control", "no-cache, no-transform");
      reply.raw.setHeader("Connection", "keep-alive");
      reply.hijack();
      reply.raw.flushHeaders();

      let unsubscribe: () => void = () => undefined;
      let heartbeat: NodeJS.Timeout | undefined;
      let closed = false;
      const close = () => {
        if (closed) return;
        closed = true;
        unsubscribe();
        if (heartbeat) clearInterval(heartbeat);
        if (!reply.raw.writableEnded) reply.raw.end();
      };

      try {
        unsubscribe = retrievalUploads.subscribe(uploadId, (progress) => {
          if (closed || reply.raw.writableEnded) return;
          reply.raw.write(
            `event: progress\ndata: ${JSON.stringify(progress)}\n\n`,
          );
          if (progress.phase === "complete" || progress.phase === "failed") {
            queueMicrotask(close);
          }
        });
      } catch (error) {
        const status = error instanceof RetrievalUploadNotFoundError ? 404 : 500;
        reply.raw.write(
          `event: error\ndata: ${JSON.stringify({
            status,
            message: error instanceof Error
              ? error.message
              : "Progress stream failed.",
          })}\n\n`,
        );
        close();
        return reply;
      }
      heartbeat = setInterval(() => {
        if (!reply.raw.writableEnded) reply.raw.write(": keep-alive\n\n");
      }, 15_000);
      reply.raw.once("close", close);
      return reply;
    },
  );

  app.post("/api/ai-editor/retrieval/search", async (request, reply) => {
    const parsedRequest = retrievalSearchRequestSchema.safeParse(request.body);
    if (!parsedRequest.success) {
      return reply.code(400).send({
        error: {
          code: "invalid-retrieval-request",
          message: "The document retrieval search request is invalid.",
          issues: validationIssues(parsedRequest.error),
        },
      });
    }
    const lifecycle = bindRequestAbort(request);
    try {
      return reply.send(
        await retrieval.search(parsedRequest.data, lifecycle.signal),
      );
    } catch (error) {
      if (error instanceof RetrievalUnavailableError) {
        return reply.code(503).send({
          error: { code: "retrieval-unavailable", message: error.message },
        });
      }
      if (error instanceof RetrievalIndexNotFoundError) {
        return reply.code(409).send({
          error: { code: "retrieval-index-stale", message: error.message },
        });
      }
      request.log.error({ error }, "Retrieval search failed");
      return reply.code(502).send({
        error: {
          code: "retrieval-search-failed",
          message: "The document retrieval search failed.",
        },
      });
    } finally {
      lifecycle.dispose();
    }
  });
}
