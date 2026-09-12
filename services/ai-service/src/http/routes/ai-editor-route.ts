import type { FastifyInstance } from "fastify";
import { z } from "zod";
import {
  AiProviderContractError,
  aiEditRequestSchema,
  createAiTransportResponse,
} from "../../protocol/lunar-ai-edit-v1.js";
import {
  AiProviderOutputError,
  AiProviderUnavailableError,
  type AiProvider,
} from "../../providers/provider.js";
import { bindRequestAbort } from "../request-lifecycle.js";
import { validationIssues } from "../validation.js";

export function registerAiEditorRoute(
  app: FastifyInstance,
  provider: AiProvider,
) {
  app.post("/api/ai-editor/chat", async (request, reply) => {
    const parsedRequest = aiEditRequestSchema.safeParse(request.body);
    if (!parsedRequest.success) {
      return reply.code(400).send({
        error: {
          code: "invalid-request",
          message: "The AI edit request does not match lunar-ai-edit/v1.",
          issues: validationIssues(parsedRequest.error),
        },
      });
    }

    const lifecycle = bindRequestAbort(request, reply);
    try {
      const providerResult = await provider.respond(parsedRequest.data, {
        signal: lifecycle.signal,
      });
      return reply.send(
        createAiTransportResponse(parsedRequest.data, providerResult),
      );
    } catch (error) {
      if (error instanceof AiProviderUnavailableError) {
        return reply.code(503).send({
          error: {
            code: "provider-unavailable",
            message: error.message,
          },
        });
      }
      if (error instanceof AiProviderOutputError) {
        return reply.code(502).send({
          error: {
            code: "invalid-provider-response",
            message: error.message,
          },
        });
      }
      if (error instanceof z.ZodError) {
        return reply.code(502).send({
          error: {
            code: "invalid-provider-response",
            message: "The AI provider returned an invalid result.",
            issues: validationIssues(error),
          },
        });
      }
      if (error instanceof AiProviderContractError) {
        return reply.code(502).send({
          error: {
            code: error.code,
            message: error.message,
          },
        });
      }
      request.log.error({ error }, "AI provider request failed");
      return reply.code(502).send({
        error: {
          code: "provider-failed",
          message: "The AI provider request failed.",
        },
      });
    } finally {
      lifecycle.dispose();
    }
  });
}
