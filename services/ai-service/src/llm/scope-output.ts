import { z } from "zod";
import { AiProviderOutputError } from "../providers/provider.js";

const scopeResolutionOutputSchema = z
  .object({
    scope: z.enum(["selection", "document"]),
    summary: z.string().trim().min(1).max(10_000),
  })
  .strict();

export type ScopeResolutionOutput = z.infer<
  typeof scopeResolutionOutputSchema
>;

function unwrapJsonFence(value: string) {
  const match = /^```(?:json)?\s*([\s\S]*?)\s*```$/i.exec(value.trim());
  return match?.[1] ?? value.trim();
}

export function parseScopeResolutionOutput(
  value: string,
): ScopeResolutionOutput {
  try {
    return scopeResolutionOutputSchema.parse(
      JSON.parse(unwrapJsonFence(value)),
    );
  } catch {
    throw new AiProviderOutputError();
  }
}
