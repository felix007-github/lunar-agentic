import { startStudioRunService } from './studio-runs-fixture.mjs';
import { createServer } from "node:http";

// Isolated transport tests inject a chat-store fault double. The HTTP routing,
// CORS, SSE, chat orchestration and run persistence use the real Lunar API.
export async function startCoreFixture(provider, controls = {}) {
  const messages = new Map();
  const writes = [];
  let sequence = 0;
  let failure;
  const server = createServer(async (req, res) => {
    try {
      const url = new URL(req.url, "http://localhost");
      if (url.pathname === "/provider") {
        let body = "";
        for await (const chunk of req) body += chunk;
        res.setHeader("Content-Type", "application/x-ndjson");
        return await provider(JSON.parse(body), res);
      }
      const match = url.pathname.match(
        /^\/api\/review-cases\/([^/]+)\/chat-messages(?:\/([^/]+))?$/
      );
      if (!match) {
        res.writeHead(404);
        res.end("{}");
        return;
      }
      const [, documentId, messageId] = match;
      const records = messages.get(documentId) ?? new Map();
      messages.set(documentId, records);
      res.setHeader("Content-Type", "application/json");
      if (req.method === "GET") {
        if (controls.failLoad?.()) {
          res.writeHead(503);
          res.end("{}");
          return;
        }
        if (messageId) {
          const message = records.get(messageId);
          res.writeHead(message ? 200 : 404);
          res.end(JSON.stringify(message ?? {}));
          return;
        }
        const before = Number(url.searchParams.get("before")) || Infinity;
        const all = [...records.values()]
          .filter((message) => message.sequence < before)
          .sort((a, b) => a.sequence - b.sequence);
        const size = controls.historyPageSize?.() ?? 100;
        res.end(
          JSON.stringify({
            items: all.slice(-size),
            has_more: all.length > size,
          })
        );
      } else if (req.method === "PUT") {
        let body = "";
        for await (const chunk of req) body += chunk;
        const message = JSON.parse(body);
        writes.push({ documentId, messageId, message });
        if (controls.failSave?.()) {
          res.writeHead(503);
          res.end("{}");
          return;
        }
        const existing = records.get(messageId);
        const saved = {
          ...message,
          id: messageId,
          review_case_id: documentId,
          sequence: existing?.sequence ?? ++sequence,
          created_at: existing?.created_at ?? new Date().toISOString(),
        };
        records.set(messageId, saved);
        res.end(JSON.stringify(saved));
      } else {
        res.writeHead(405);
        res.end("{}");
      }
    } catch (error) {
      failure = error;
      res.destroy(error);
    }
  });
  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", resolve);
  });
  return {
    url: `http://127.0.0.1:${server.address().port}`,
    messages,
    writes,
    check() {
      if (failure) throw failure;
    },
    async close() {
      server.closeAllConnections();
      await new Promise((resolve) => server.close(resolve));
    },
  };
}

export async function startOrchestrator(coreUrl, origin, options = {}) {
  return startStudioRunService({ service: 'orchestrator', coreUrl, origin, ...options });
}
