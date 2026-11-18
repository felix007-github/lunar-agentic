import { execFile, spawn } from "node:child_process";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { createInterface } from "node:readline";
import { createServer } from "node:http";

// Core persistence remains a test double; HTTP routing, CORS, SSE, history
// orchestration and the Core HTTP client are production Orchestrator code.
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

export async function startOrchestrator(coreUrl, origin) {
  const service = new URL(
    "../../../../services/orchestrator/",
    import.meta.url
  );
  const python = new URL(
    process.platform === "win32"
      ? ".venv/Scripts/python.exe"
      : ".venv/bin/python",
    service
  );
  const child = spawn(
    fileURLToPath(python),
    [
      fileURLToPath(new URL("./fixtures/orchestrator-sse.py", import.meta.url)),
      "--core-url",
      coreUrl,
      "--origin",
      origin,
    ],
    {
      cwd: fileURLToPath(service),
      env: {
        ...process.env,
        PYTHONPATH: fileURLToPath(new URL("src", service)),
        PYTHONUTF8: "1",
      },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    }
  );
  async function stop() {
    if (!child.pid || child.exitCode !== null || child.signalCode !== null)
      return;
    const exited = once(child, "exit");
    if (process.platform === "win32") {
      // uv's Windows venv executable launches a second Python process.
      await new Promise((resolve) =>
        execFile(
          "taskkill",
          ["/PID", String(child.pid), "/T", "/F"],
          { windowsHide: true },
          () => resolve()
        )
      );
    } else child.kill();
    await exited;
  }
  let diagnostics = "";
  child.stderr.on("data", (chunk) => {
    diagnostics = (diagnostics + chunk).slice(-8000);
  });
  const lines = createInterface({ input: child.stdout });
  let timer;
  try {
    const url = await new Promise((resolve, reject) => {
      timer = setTimeout(
        () =>
          reject(new Error(`Orchestrator startup timed out: ${diagnostics}`)),
        30_000
      );
      lines.once("line", resolve);
      child.once("error", reject);
      child.once("exit", (code) =>
        reject(new Error(`Orchestrator exited (${code}): ${diagnostics}`))
      );
    });
    const deadline = Date.now() + 30_000;
    while (true) {
      try {
        const response = await fetch(`${url}/health`, {
          signal: AbortSignal.timeout(1000),
        });
        if (response.ok) break;
      } catch {
        /* The listener is bound before the app starts. */
      }
      if (Date.now() > deadline || child.exitCode !== null)
        throw new Error(`Orchestrator not ready: ${diagnostics}`);
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    return { url, close: stop };
  } catch (error) {
    await stop();
    throw error;
  } finally {
    clearTimeout(timer);
    lines.close();
  }
}
