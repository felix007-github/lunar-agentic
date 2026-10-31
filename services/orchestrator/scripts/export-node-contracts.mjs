// Build-time migration tool only. Python runtime never imports or starts Node.
import { createRequire } from "node:module";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import * as edit from "../../ai-service/src/protocol/lunar-ai-edit-v1.ts";
import { aiConversationExchangeSchema } from "../../ai-service/src/protocol/lunar-ai-edit-v1/request.ts";
import * as consolidation from "../../ai-service/src/protocol/consolidation-chat-v1.ts";
import * as validation from "../../ai-service/src/protocol/consolidation-validation-v1.ts";
import * as retrieval from "../../ai-service/src/protocol/hybrid-retrieval.ts";
import { modelOutputSchema } from "../../ai-service/src/llm/model-output.ts";
import { nodeReferenceSchema } from "../../ai-service/src/chat/node-reference.ts";
import { chatMessageSchema, chatPageSchema } from "../../ai-service/src/chat/core-chat-store.ts";
import * as fixtures from "../../ai-service/test/fixtures.ts";
const require = createRequire(new URL("../../ai-service/package.json", import.meta.url));
const { z } = require("zod");
const ts = require("typescript");
const root = new URL("../src/orchestrator/", import.meta.url);
const output = new URL("schemas/contracts/", root);
await mkdir(output, { recursive: true });
const schemas = {
  edit_request: edit.aiEditRequestSchema, provider_result: edit.aiProviderResultSchema,
  edit_response: edit.aiEditTransportResponseSchema, proposal: edit.aiEditProposalSchema,
  exchange: aiConversationExchangeSchema, model_output: modelOutputSchema,
  consolidation_request: consolidation.consolidationChatRequestSchema,
  validation_request: validation.consolidationValidationRequestSchema,
  validation_result: validation.consolidationValidationProviderResultSchema,
  validation_response: validation.consolidationValidationResponseSchema,
  upload_start: retrieval.retrievalIndexStartRequestSchema,
  upload_batch: retrieval.retrievalIndexBatchRequestSchema,
  upload_commit: retrieval.retrievalIndexCommitRequestSchema,
  chat_message: chatMessageSchema, chat_page: chatPageSchema, node_reference: nodeReferenceSchema,
};
for (const [name, schema] of Object.entries(schemas)) {
  const value = z.toJSONSchema(schema, { io: "input", override({ zodSchema, jsonSchema }) {
    const checks = zodSchema._zod.def.checks ?? [];
    if (checks.some(c => c._zod.def.check === "overwrite" && String(c._zod.def.tx).includes("trim"))) {
      jsonSchema["x-trim"] = true;
    }
  }});
  await writeFile(new URL(`${name}.json`, output), JSON.stringify(value, null, 2) + "\n");
}
const prompts = {};
const sources = {};
for (const filename of ["prompt.ts", "consolidation-chat-prompt.ts", "consolidation-validation-prompt.ts"]) {
  const source = await readFile(new URL(`../../ai-service/src/llm/${filename}`, import.meta.url), "utf8");
  sources[filename] = createHash("sha256").update(source).digest("hex");
  const ast = ts.createSourceFile(filename, source, ts.ScriptTarget.Latest, true);
  for (const statement of ast.statements) {
    if (!ts.isVariableStatement(statement)) continue;
    for (const declaration of statement.declarationList.declarations) {
      const init = declaration.initializer;
      if (init && (ts.isNoSubstitutionTemplateLiteral(init) || ts.isStringLiteral(init))) {
        prompts[`${filename}:${declaration.name.text}`] = init.text;
      }
    }
  }
}
await mkdir(new URL("services/gateway/", root), { recursive: true });
await writeFile(new URL("services/gateway/prompts.json", root), JSON.stringify({ sources, prompts }, null, 2) + "\n");
const cases = Object.fromEntries(Object.entries(fixtures).filter(([name]) => name.startsWith("create") && name !== "createProposal")
  .map(([name, factory]) => [name, factory()]));
await writeFile(new URL("../tests/fixtures/edit-v1.json", import.meta.url), JSON.stringify(cases, null, 2) + "\n");
console.log(`Exported ${Object.keys(schemas).length} contracts, ${Object.keys(prompts).length} prompts and ${Object.keys(cases).length} fixtures.`);
