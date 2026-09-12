import type { FastifyInstance } from "fastify";
import { z } from "zod";
import {
  consolidationChatRequestSchema,
  createConsolidationChatResponse,
} from "../../protocol/consolidation-chat-v1.js";
import {
  ConsolidationValidationContractError,
  consolidationValidationRequestSchema,
  createConsolidationValidationResponse,
} from "../../protocol/consolidation-validation-v1.js";
import {
  AiProviderOutputError,
  AiProviderUnavailableError,
  type AiProvider,
} from "../../providers/provider.js";
import { bindRequestAbort } from "../request-lifecycle.js";
import { validationIssues } from "../validation.js";

export function registerConsolidationRoutes(
  app: FastifyInstance,
  provider: AiProvider,
) {
  app.post("/api/ai-editor/consolidation/chat", async (request, reply) => {
    const parsedRequest = consolidationChatRequestSchema.safeParse(request.body);
    if (!parsedRequest.success) {
      return reply.code(400).send({
        error: {
          code: "invalid-consolidation-chat-request",
          message: "The request does not match consolidation-chat/v1.",
          issues: validationIssues(parsedRequest.error),
        },
      });
    }
    if (!provider.chatConsolidation) {
      return reply.code(503).send({
        error: {
          code: "consolidation-chat-provider-unavailable",
          message: "The configured AI provider does not support consolidation chat.",
        },
      });
    }

    const lifecycle = bindRequestAbort(request, reply);
    try {
      const result = await provider.chatConsolidation(parsedRequest.data, {
        signal: lifecycle.signal,
      });
      return reply.send(
        createConsolidationChatResponse(parsedRequest.data, result),
      );
    } catch (error) {
      if (error instanceof AiProviderUnavailableError) {
        return reply.code(503).send({
          error: { code: "provider-unavailable", message: error.message },
        });
      }
      if (error instanceof AiProviderOutputError || error instanceof z.ZodError) {
        return reply.code(502).send({
          error: {
            code: "invalid-provider-response",
            message: error instanceof AiProviderOutputError
              ? error.message
              : "The AI provider returned an invalid chat response.",
          },
        });
      }
      request.log.error({ error }, "AI consolidation chat failed");
      return reply.code(502).send({
        error: {
          code: "provider-failed",
          message: "The AI consolidation chat request failed.",
        },
      });
    } finally {
      lifecycle.dispose();
    }
  });

  app.post("/api/ai-editor/validation", async (request, reply) => {
    const parsedRequest = consolidationValidationRequestSchema.safeParse(
      request.body,
    );
    if (!parsedRequest.success) {
      return reply.code(400).send({
        error: {
          code: "invalid-validation-request",
          message: "The request does not match document-validation/v1.",
          issues: validationIssues(parsedRequest.error),
        },
      });
    }
    if (!provider.validateConsolidation) {
      return reply.code(503).send({
        error: {
          code: "validation-provider-unavailable",
          message: "The configured AI provider does not support validation.",
        },
      });
    }

    const lifecycle = bindRequestAbort(request, reply);
    try {
      const providerResult = await provider.validateConsolidation(
        parsedRequest.data,
        { signal: lifecycle.signal },
      );
      return reply.send(
        createConsolidationValidationResponse(
          parsedRequest.data,
          providerResult,
        ),
      );
    } catch (error) {
      if (error instanceof AiProviderUnavailableError) {
        return reply.code(503).send({
          error: { code: "provider-unavailable", message: error.message },
        });
      }
      if (
        error instanceof AiProviderOutputError ||
        error instanceof ConsolidationValidationContractError ||
        error instanceof z.ZodError
      ) {
        return reply.code(502).send({
          error: {
            code: "invalid-provider-response",
            message:
              error instanceof AiProviderOutputError ||
                error instanceof ConsolidationValidationContractError
                ? error.message
                : "The AI provider returned an invalid validation result.",
          },
        });
      }
      request.log.error({ error }, "AI consolidation validation failed");
      return reply.code(502).send({
        error: {
          code: "provider-failed",
          message: "The AI consolidation validation request failed.",
        },
      });
    } finally {
      lifecycle.dispose();
    }
  });
}
