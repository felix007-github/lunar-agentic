// Optional migration check; run from services/ai-service with its installed tsx.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import {
  retrievalIndexRequestSchema,
  retrievalSearchRequestSchema,
} from "../../ai-service/src/protocol/hybrid-retrieval.ts";
import { createRetrievalIndexId } from "../../ai-service/src/retrieval/hybrid-retrieval-service.ts";

const fixture = JSON.parse(await readFile(
  new URL("../tests/fixtures/retrieval-v1.json", import.meta.url), "utf8",
));
const request = retrievalIndexRequestSchema.parse(fixture.indexRequest);
retrievalSearchRequestSchema.parse(fixture.searchRequest);
assert.equal(createRetrievalIndexId(request.conversationId, request.documentId, request.baseVersion),
  fixture.expectedIndexId);
assert.equal(retrievalIndexRequestSchema.safeParse({
  ...request, chunks: [request.chunks[0], request.chunks[0]],
}).success, false);
assert.equal(retrievalIndexRequestSchema.safeParse({
  ...request, documentId: "😀".repeat(129),
}).success, false);
console.log("Shared retrieval fixtures and index identity pass the existing Node contracts.");
