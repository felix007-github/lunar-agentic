import assert from "node:assert/strict";
import { startCoreFixture } from "./fixtures/orchestrator-fixture.mjs";
import { startLunarApiFixture } from "./fixtures/lunar-api-fixture.mjs";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer";
import { createServer } from "vite";

// Isolated real-browser test of the production Assistant, without credentials,
// production documents, or changes to the application's index.html/App.tsx.
const streams = [];
const waiters = [];
const requests = [];
let failSave = false;
let failLoad = false;
let historyPageSize = 100;
const nextStream = () =>
  streams.length
    ? Promise.resolve(streams.shift())
    : new Promise((resolve, reject) => {
        const deliver = (stream) => {
          clearTimeout(timer);
          resolve(stream);
        };
        const timer = setTimeout(() => {
          waiters.splice(waiters.indexOf(deliver), 1);
          reject(
            new Error(
              "The browser did not start a model request within 20 seconds."
            )
          );
        }, 20_000);
        waiters.push(deliver);
      });
const core = await startCoreFixture(
  async (request, res) => {
    requests.push(request);
    res.setHeader("Content-Type", "application/x-ndjson");
    res.flushHeaders();
    if (
      request.requestMode === "scope-resolution" &&
      ["Replace Beta with Gamma", "Explain Beta"].includes(request.instruction)
    ) {
      res.end(
        JSON.stringify({
          type: "result",
          payload: {
            kind: "scope-resolution",
            scope: "selection",
            summary: "Current selection",
          },
        }) + "\n"
      );
      return;
    }
    let result;
    let onClose;
    const closed = new Promise((resolve) => {
      onClose = resolve;
    });
    const stream = {
      request,
      closed: false,
      send(type, payload) {
        if (type === "result") {
          result = payload;
          if (payload.kind === "proposal")
            result = {
              ...payload,
              proposal: {
                ...payload.proposal,
                protocolVersion: request.protocolVersion,
                offsetUnit: request.offsetUnit,
                requestId: request.requestId,
                operations: [
                  {
                    operationId: "op-1",
                    type: "replace_text",
                    target: {
                      sourceKey: "text-1",
                      from: 0,
                      to: 4,
                      expectedText: "Beta",
                    },
                    value: "Gamma",
                  },
                ],
              },
            };
        } else res.write(JSON.stringify({ type, payload }) + "\n");
      },
      end() {
        if (result)
          res.write(JSON.stringify({ type: "result", payload: result }) + "\n");
        res.end();
      },
      waitForClose() {
        return closed;
      },
    };
    res.on("close", () => {
      stream.closed = true;
      onClose();
    });
    const waiting = waiters.shift();
    if (waiting) waiting(stream);
    else streams.push(stream);
    return;
  },
  {
    failSave: () => failSave,
    failLoad: () => failLoad,
    historyPageSize: () => historyPageSize,
  }
);
const { messages, writes } = core;
let entry;
let aiUrl;
const vite = await createServer({
  resolve: { alias: { "@": fileURLToPath(new URL("../../src", import.meta.url)) } },
  cacheDir: fileURLToPath(new URL("../../node_modules/.vite-e2e/chat-sse", import.meta.url)),
  root: fileURLToPath(new URL("../..", import.meta.url)),
  configFile: false,
  logLevel: "error",
  esbuild: { jsx: "automatic" },
  optimizeDeps: {
    entries: [],
    include: [
      "react",
      "react-dom/client",
      "react-redux",
      "@reduxjs/toolkit",
      "antd",
      "@ant-design/icons",
      "react-markdown",
      "remark-gfm",
      "remark-parse",
      "remend",
      "unified",
    ],
  },
  define: {
    "import.meta.env.VITE_AI_EDITOR_ENDPOINT": "window.sseTestAiEndpoint",
    "import.meta.env.VITE_AI_RETRIEVAL_ENDPOINT":
      JSON.stringify("/unused-retrieval"),
  },
  server: { host: "127.0.0.1", port: 0, strictPort: false },
  plugins: [
    {
      name: "isolated-assistant-sse-test",
      resolveId(id) {
        if (id === "/sse-test-entry.tsx") return "\0sse-test-entry.tsx";
      },
      load(id) {
        if (id === "\0sse-test-entry.tsx") return entry;
      },
      configureServer(server) {
        server.middlewares.use(async (req, res, next) => {
          if (req.url === "/sse-test") {
            res.setHeader("Content-Type", "text/html");
            res.end(
              await server.transformIndexHtml(
                "/sse-test",
                `<div id="root"></div><script>window.sseTestAiEndpoint = ${JSON.stringify(
                  aiUrl + "/api/ai-editor/chat"
                )};</script><script type="module" src="/sse-test-entry.tsx"></script>`
              )
            );
            return;
          }
          next();
        });
      },
    },
  ],
});

await vite.listen();
const frontendOrigin = new URL(vite.resolvedUrls.local[0]).origin;
let ai;
try {
  ai = await startLunarApiFixture({
    mode: "studio", origin: frontendOrigin, providerUrl: core.url, legacyChat: true,
  });
} catch (error) {
  await vite.close();
  await core.close();
  throw error;
}
aiUrl = ai.url;
entry = `
import React from 'react';
import { createRoot } from 'react-dom/client';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import chatReducer from '/src/store/slices/chat-slice.ts';
import { Assistant } from '/src/components/assistant/Assistant.tsx';
import { createHttpChatHistoryStore } from '/src/models/assistant/chat-history.ts';
const historyStore = createHttpChatHistoryStore(import.meta.env.VITE_AI_EDITOR_ENDPOINT);
const reduxStore = configureStore({ reducer: { chat: chatReducer } });
window.chatReduxStore = reduxStore;
window.sseTestCalls = { preview: 0, accepted: 0, revealed: [] };
const nodeReferences = ['Gamma', 'Delta'].map((label, index) => ({ version: 1, nodeType: 'paragraph',
  path: [index], label, occurrenceCount: 1, textHash: '1234567890abcdef', beforeHash: '', afterHash: '', documentHash: 'abcdef1234567890' }));
const version = { generation: 1, revision: 1 };
const editorRef = { current: {
  async getAiContext() { return { ok: true, value: {
    baseVersion: version,
    context: { selection: { kind: 'text', range: {
      sourceKey: 'text-1', from: 0, to: 4, expectedText: 'Beta'
    } } }
  } }; },
  async holdAiSelection() { return true; },
  async releaseAiSelection() { return true; },
  async previewAiEditProposal(proposal) {
    window.sseTestCalls.preview++;
    return { kind: 'preview', preview: {
      ...proposal, changes: [{ operationId: 'op-1', sourceKey: 'text-1', before: 'Beta', after: 'Gamma' }]
    } };
  },
  async acceptAiEditPreview() { window.sseTestCalls.accepted++; return { kind: 'accepted', nodeReferences }; },
  async revealAiEditNode(reference) { window.sseTestCalls.revealed.push(reference.label); return !window.nodeDeleted; },
  async rejectAiEditPreview() { return { kind: 'discarded' }; }
} };
function App() {
  const [preview, setPreview] = React.useState({ stale: false });
  const [documentId, setDocumentId] = React.useState('sse-test');
  window.switchDocument = (id) => { setPreview({ stale: false }); setDocumentId(id); };
  return React.createElement(Assistant, { editorRef, editorMode: 'rich', documentId, historyStore,
    preview, onPreviewChange: setPreview, style: { width: 420, height: 850 } });
}
createRoot(document.getElementById('root')).render(React.createElement(React.StrictMode, null,
  React.createElement(Provider, { store: reduxStore }, React.createElement(App))));
`;

let browser;
try {
  browser = await puppeteer.launch({ headless: "shell", timeout: 60_000 });
  const page = await browser.newPage();
  await ai.authenticatePage(page);
  page.setDefaultTimeout(20_000);
  const errors = [];
  const browserRequests = [];
  page.on("request", (request) => browserRequests.push(request.url()));
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`${vite.resolvedUrls.local[0]}sse-test`, {
    waitUntil: "networkidle0",
  });
  const input = '[data-testid="ai-editor-instruction"]';
  await page.waitForSelector(input);
  const originalInputStyle = await page.$eval(input, (element) => ({
    border: getComputedStyle(element.parentElement).border,
    radius: getComputedStyle(element.parentElement).borderRadius,
  }));

  async function submit(text) {
    await page.waitForSelector(`${input}:not(:disabled)`);
    await page.click(input);
    await page.keyboard.down("Control");
    await page.keyboard.press("a");
    await page.keyboard.up("Control");
    await page.type(input, text);
    await page.click('button[aria-label="Send"]');
    return nextStream();
  }
  async function waitForMessage(text) {
    await page.waitForFunction(
      (value) =>
        [
          ...document.querySelectorAll(
            ".ai-edit-assistant__message--assistant"
          ),
        ].some((element) => element.textContent.includes(value)),
      {},
      text
    );
  }

  let stream = await submit("Hello");
  assert.equal(stream.request.requestMode, "scope-resolution");
  await page.waitForSelector('[data-testid="ai-editor-reply-pending"]');
  assert.equal(
    await page.$('[data-testid="ai-editor-progress"]'),
    null,
    "Ordinary chat must not show the document progress card while awaiting text"
  );
  stream.send("message-delta", { delta: "你好😀" });
  await page.waitForSelector('[data-testid="ai-editor-streaming-message"]');
  assert.equal(
    await page.$eval(
      '[data-testid="ai-editor-streaming-message"]',
      (element) => element.textContent
    ),
    "你好😀"
  );
  assert.equal(
    await page.evaluate(
      () =>
        window.chatReduxStore.getState().chat.documents["sse-test"].request.text
    ),
    "你好😀",
    "SSE fragments must reach Redux before being displayed"
  );
  assert.equal(await page.$('[data-testid="ai-editor-reply-pending"]'), null);
  assert.equal(
    [...messages.get("sse-test").values()].filter((m) => m.role === "assistant")
      .length,
    0,
    "SSE fragments must never be persisted as completed messages"
  );
  stream.send("progress", { stage: "generating", message: "Still generating" });
  stream.send("message-delta", { delta: "，有什么" });
  await page.waitForFunction(
    () =>
      document.querySelector('[data-testid="ai-editor-streaming-message"]')
        ?.textContent === "你好😀，有什么"
  );
  assert.equal(
    await page.$('[data-testid="ai-editor-progress"]'),
    null,
    "Later server progress must not cover a streaming reply"
  );
  assert.equal(await page.evaluate(() => window.sseTestCalls.preview), 0);
  stream.send("result", {
    kind: "message",
    message: "你好😀，有什么可以帮你？",
  });
  stream.end();
  await waitForMessage("有什么可以帮你");
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(
    await page.$('[data-testid="ai-editor-streaming-message"]'),
    null
  );
  assert.equal(await page.$('[data-testid="ai-editor-reply-pending"]'), null);
  assert.equal(await page.$('[data-testid="ai-editor-progress"]'), null);
  assert.equal(
    (await page.$$(".ai-edit-assistant__message--assistant")).length,
    1
  );
  const completedState = await page.evaluate(
    () => window.chatReduxStore.getState().chat.documents["sse-test"]
  );
  assert.equal(completedState.request.text, "");
  assert.equal(completedState.request.busy, false);
  assert.equal(
    completedState.messages.filter((item) => item.role === "assistant").length,
    1
  );
  assert.ok(completedState.messages.at(-1).text.includes("有什么可以帮你"));
  assert.equal((await page.$$(".ai-edit-assistant__message--error")).length, 0);
  assert.equal(
    requests.length,
    1,
    "A direct answer must not trigger a second model request"
  );
  assert.equal(await page.$eval(input, (element) => element.value), "");

  stream = await submit("Stop this reply");
  await page.waitForSelector('[data-testid="ai-editor-reply-pending"]');
  assert.equal(stream.request.requestMode, "scope-resolution");
  assert.equal(stream.request.conversation.exchanges.length, 1);
  assert.deepEqual(stream.request.conversation.exchanges[0], {
    instruction: "Hello",
    response: "你好😀，有什么可以帮你？",
    outcome: "message",
  });
  stream.send("message-delta", { delta: "取消时的临时内容" });
  await page.waitForSelector('[data-testid="ai-editor-streaming-message"]');
  await page.click('button[aria-label="Stop generating"]');
  await waitForMessage("已停止生成");
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(
    await page.$('[data-testid="ai-editor-streaming-message"]'),
    null
  );
  assert.equal(await page.$('[data-testid="ai-editor-reply-pending"]'), null);
  assert.equal(await page.$('[data-testid="ai-editor-progress"]'), null);
  assert.equal(
    await page.evaluate(() =>
      document.body.textContent.includes("取消时的临时内容")
    ),
    false
  );
  await stream.waitForClose();
  assert.equal(stream.closed, true);
  assert.equal(requests.length, 2);

  stream = await submit("Break this connection");
  assert.equal(
    stream.request.conversation.exchanges.length,
    1,
    "Cancelled text must not enter history"
  );
  stream.send("message-delta", { delta: "不完整回复" });
  stream.end();
  await waitForMessage("AI provider request failed");
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(await page.evaluate(() => window.sseTestCalls.preview), 0);
  assert.equal(
    await page.$('[data-testid="ai-editor-streaming-message"]'),
    null
  );
  assert.equal(await page.$('[data-testid="ai-editor-reply-pending"]'), null);
  assert.equal(await page.$('[data-testid="ai-editor-progress"]'), null);
  assert.equal(requests.length, 3);

  stream = await submit("Replace Beta with Gamma");
  assert.equal(
    stream.request.conversation.exchanges.length,
    1,
    "Incomplete replies must not enter history"
  );
  assert.equal(
    requests.length,
    5,
    "Editing must retain the scope + edit workflow"
  );
  assert.equal(requests[3].requestMode, "scope-resolution");
  assert.notEqual(stream.request.requestMode, "scope-resolution");
  await page.waitForSelector('[data-testid="ai-editor-progress"]');
  assert.equal(await page.$('[data-testid="ai-editor-reply-pending"]'), null);
  assert.equal(await page.evaluate(() => window.sseTestCalls.preview), 0);
  stream.send("result", {
    kind: "proposal",
    proposal: {
      proposalId: "sse-proposal",
      baseVersion: stream.request.baseVersion,
      summary: "Replace selected text",
      operations: [],
    },
  });
  stream.end();
  await page.waitForSelector('[data-testid="ai-editor-preview"]');
  assert.equal(await page.evaluate(() => window.sseTestCalls.preview), 1);
  assert.equal(await page.evaluate(() => window.sseTestCalls.accepted), 0);
  await page.waitForSelector('[data-testid="ai-editor-reject"]:not(:disabled)');
  await page.click('[data-testid="ai-editor-reject"]');
  await page.waitForSelector(`${input}:not(:disabled)`);

  stream = await submit("Explain Beta");
  await page.waitForSelector('[data-testid="ai-editor-progress"]');
  stream.send("message-delta", { delta: "Beta is the selected text." });
  await page.waitForSelector('[data-testid="ai-editor-streaming-message"]');
  assert.equal(
    await page.$('[data-testid="ai-editor-progress"]'),
    null,
    "A document workflow that returns an explanation should display only the answer"
  );
  stream.send("result", {
    kind: "message",
    message: "Beta is the selected text.",
  });
  stream.end();
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(await page.$('[data-testid="ai-editor-progress"]'), null);
  assert.equal(
    await page.$('[data-testid="ai-editor-streaming-message"]'),
    null
  );

  stream = await submit("Hello again");
  await page.waitForSelector('[data-testid="ai-editor-reply-pending"]');
  assert.equal(
    await page.$('[data-testid="ai-editor-progress"]'),
    null,
    "A new ordinary chat must reset the previous document workflow display"
  );
  await page.click('button[aria-label="Stop generating"]');
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(await page.$('[data-testid="ai-editor-reply-pending"]'), null);
  await stream.waitForClose();
  assert.equal(stream.closed, true);
  assert.equal(requests.length, 8);

  await page.click(".assistant-panel__title");
  await page.waitForFunction(
    (border) =>
      getComputedStyle(
        document.querySelector('[data-testid="ai-editor-instruction"]')
          .parentElement
      ).border === border,
    {},
    originalInputStyle.border
  );
  assert.deepEqual(
    await page.$eval(input, (element) => ({
      border: getComputedStyle(element.parentElement).border,
      radius: getComputedStyle(element.parentElement).borderRadius,
    })),
    originalInputStyle
  );

  // Reload restores display history and bounded model context, with no replayed edits.
  const saved = [...messages.get("sse-test").values()];
  assert.ok(saved.some((m) => m.status === "stopped"));
  assert.ok(saved.some((m) => m.status === "error"));
  assert.ok(
    saved.some(
      (m) =>
        m.status === "rejected" &&
        m.metadata_json.exchange.outcome === "rejected"
    )
  );
  assert.ok(
    saved.every(
      (m) =>
        !m.content.includes("取消时的临时内容") &&
        !m.content.includes("不完整回复")
    )
  );
  const savedCount = saved.length;
  await page.reload({ waitUntil: "networkidle0" });
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(
    (await page.$$(".ai-edit-assistant__message")).length,
    savedCount
  );
  assert.equal(
    await page.evaluate(
      () =>
        window.chatReduxStore.getState().chat.documents["sse-test"].messages
          .length
    ),
    savedCount
  );
  assert.equal(await page.evaluate(() => window.sseTestCalls.preview), 0);
  assert.equal(await page.$('[data-testid="ai-editor-preview"]'), null);
  stream = await submit("Reloaded chat");
  assert.deepEqual(
    stream.request.conversation.exchanges.map((e) => e.outcome),
    ["message", "rejected", "message"]
  );
  stream.send("result", { kind: "message", message: "History restored." });
  stream.end();
  await page.waitForSelector(`${input}:not(:disabled)`);

  // Accept and pending proposal states survive reload; neither is actionable history.
  async function propose() {
    const current = await submit("Replace Beta with Gamma");
    current.send("result", {
      kind: "proposal",
      proposal: {
        proposalId: `proposal-${requests.length}`,
        baseVersion: current.request.baseVersion,
        summary: "Replace selected text",
        operations: [],
      },
    });
    current.end();
    await page.waitForSelector('[data-testid="ai-editor-preview"]');
    await page.waitForSelector(
      '[data-testid="ai-editor-accept"]:not(:disabled)'
    );
  }
  await propose();
  failSave = true;
  await page.click('[data-testid="ai-editor-accept"]');
  await page.waitForSelector(
    '.ai-edit-assistant__history-notice[role="alert"]'
  );
  const countBeforeRetry = messages.get("sse-test").size;
  // Failed sync is Redux state, so navigating away must not lose the retry.
  await page.evaluate(() => window.switchDocument("sync-other-document"));
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal((await page.$$(".ai-edit-assistant__message")).length, 0);
  await page.evaluate(() => window.switchDocument("sse-test"));
  await page.waitForFunction(
    () =>
      window.chatReduxStore.getState().chat.documents["sse-test"]
        .historyStatus === "loaded"
  );
  await page.waitForSelector(
    '.ai-edit-assistant__history-notice[role="alert"]'
  );
  assert.equal(await page.$eval(input, (element) => element.disabled), true);
  assert.equal(
    await page.evaluate(
      () =>
        window.chatReduxStore
          .getState()
          .chat.documents["sse-test"].messages.filter(
            (item) => item.metadata?.proposalId
          )
          .at(-1).status
    ),
    "accepted"
  );
  failSave = false;
  await page.click(".ai-edit-assistant__history-notice button");
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(messages.get("sse-test").size, countBeforeRetry + 1);
  assert.equal(
    await page.evaluate(() => window.sseTestCalls.accepted),
    1,
    "Retry sync must not reapply the edit"
  );
  assert.ok(
    [...messages.get("sse-test").values()].some((m) => m.status === "accepted")
  );
  assert.deepEqual(
    [...messages.get("sse-test").values()]
      .find((m) => m.metadata_json.tone === "success")
      .metadata_json.nodeReferences.map((item) => item.label),
    ["Gamma", "Delta"]
  );
  await propose();
  await page.reload({ waitUntil: "networkidle0" });
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(await page.$('[data-testid="ai-editor-preview"]'), null);
  assert.equal(await page.evaluate(() => window.sseTestCalls.preview), 0);
  assert.ok(
    await page.evaluate(() =>
      document.body.textContent.includes("历史提案未确认")
    )
  );
  // Accepted destinations survive HTTP persistence, Redux rehydration and reload.
  const savedLinks =
    ".ai-edit-assistant__message--success .ai-edit-assistant__node-links";
  await page.click(savedLinks + " summary");
  await page.click(savedLinks + " button:nth-of-type(2)");
  assert.deepEqual(await page.evaluate(() => window.sseTestCalls.revealed), [
    "Delta",
  ]);
  assert.equal(
    await page.evaluate(() => window.sseTestCalls.accepted),
    0,
    "Navigation must not replay an edit"
  );
  await page.evaluate(() => {
    window.nodeDeleted = true;
  });
  await page.click(savedLinks + " button");
  await page.waitForFunction(() =>
    document.body.textContent.includes("无法准确定位")
  );
  await page.evaluate(() => {
    window.nodeDeleted = false;
  });

  // Older pages prepend messages without jumping to the bottom; a failed load can retry.
  historyPageSize = 3;
  failLoad = true;
  await page.reload({ waitUntil: "networkidle0" });
  await page.waitForSelector(
    '.ai-edit-assistant__history-notice[role="alert"]'
  );
  assert.equal(await page.$eval(input, (element) => element.disabled), true);
  failLoad = false;
  await page.click(".ai-edit-assistant__history-notice button");
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal((await page.$$(".ai-edit-assistant__message")).length, 3);
  await page.click(".ai-edit-assistant__history-more");
  await page.waitForFunction(
    () => document.querySelectorAll(".ai-edit-assistant__message").length === 6
  );
  historyPageSize = 100;

  // Switching documents aborts the old stream and resets both visible/model history.
  stream = await submit("Switch during generation");
  stream.send("message-delta", { delta: "Old document partial" });
  await page.waitForSelector('[data-testid="ai-editor-streaming-message"]');
  await page.evaluate(() => window.switchDocument("another-document"));
  await page.waitForSelector(`${input}:not(:disabled)`);
  await stream.waitForClose();
  assert.equal((await page.$$(".ai-edit-assistant__message")).length, 0);
  const switchedState = await page.evaluate(
    () => window.chatReduxStore.getState().chat.documents
  );
  assert.equal(switchedState["sse-test"].request.text, "");
  assert.equal(switchedState["sse-test"].request.busy, false);
  assert.equal(switchedState["another-document"].messages.length, 0);
  stream = await submit("New document chat");
  assert.equal(stream.request.documentId, "another-document");
  assert.equal(stream.request.conversation.exchanges.length, 0);
  stream.send("result", { kind: "message", message: "Only the new document." });
  stream.end();
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.equal(messages.get("another-document").size, 2);
  assert.ok(
    [...messages.get("sse-test").values()].every(
      (m) => !m.content.includes("Only the new document.")
    )
  );
  await page.evaluate(() => window.switchDocument("sse-test"));
  await page.waitForSelector(`${input}:not(:disabled)`);
  assert.ok(
    await page.evaluate(() => document.body.textContent.includes("已停止"))
  );
  assert.equal(
    await page.evaluate(() =>
      document.body.textContent.includes("Old document partial")
    ),
    false
  );
  // The same Markdown component renders partial, completed and restored replies.
  await page.evaluate(() => window.switchDocument("markdown-document"));
  await page.waitForSelector(`${input}:not(:disabled)`);
  stream = await submit("请展示 Markdown 格式。");
  let markdown = "# Markdown 测试\n\n这是 **加";
  stream.send("message-delta", { delta: markdown });
  await page.waitForFunction(
    () =>
      document.querySelector(
        '[data-testid="ai-editor-streaming-message"] strong'
      )?.textContent === "加"
  );
  assert.equal(
    await page.evaluate(
      () =>
        window.chatReduxStore.getState().chat.documents["markdown-document"]
          .request.text
    ),
    markdown,
    "Display-only completion must not add closing syntax to Redux"
  );
  const codeDelta =
    "粗** 和 *斜体*。\n\n- 第一项\n- 第二项\n\n> 引用\n\n```ts\nconst total = 1";
  markdown += codeDelta;
  stream.send("message-delta", { delta: codeDelta });
  await page.waitForFunction(() =>
    document
      .querySelector('[data-testid="ai-editor-streaming-message"] pre code')
      ?.textContent.includes("const total = 1")
  );
  const finalDelta =
    " + 2;\n```\n\n| 项目 | 状态 |\n| --- | --- |\n| 流式 | 完成 |\n\n公式：\\(x^2+1\\) 和 $y_i$。\n\n\\[\\frac{1}{2}\\]\n\n[文档](https://example.com)\n\n![示意图](https://example.invalid/markdown-image.png)\n\n<script>window.markdownUnsafe=1</script>";
  markdown += finalDelta;
  stream.send("message-delta", { delta: finalDelta });
  await page.waitForFunction(
    () =>
      document.querySelector(
        '[data-testid="ai-editor-streaming-message"] table td'
      )?.textContent === "流式"
  );
  assert.equal(
    await page.$$eval(
      '[data-testid="ai-editor-streaming-message"] [data-latex]',
      (nodes) => nodes.length
    ),
    3
  );
  assert.equal(await page.evaluate(() => window.markdownUnsafe), undefined);
  assert.equal(
    browserRequests.some((url) => url.includes("markdown-image.png")),
    false
  );
  const endingCode = "\n\n```text\n" + "long code line ".repeat(35) + "\n```";
  markdown += endingCode;
  stream.send("message-delta", { delta: endingCode });
  stream.send("result", { kind: "message", message: markdown });
  stream.end();
  await page.waitForSelector(`${input}:not(:disabled)`);
  await page.waitForSelector(
    ".ai-edit-assistant__message--assistant .ai-markdown h1"
  );
  assert.equal(
    await page.$$eval(
      ".ai-edit-assistant__message--assistant pre code",
      (nodes) => nodes.some((node) => node.textContent.includes("AI 处理耗时"))
    ),
    false,
    "The elapsed-time footer must not invalidate a closing code fence"
  );
  assert.equal(
    [...messages.get("markdown-document").values()].find(
      (item) => item.role === "assistant"
    ).content,
    markdown
  );
  await page.reload({ waitUntil: "networkidle0" });
  await page.evaluate(() => window.switchDocument("markdown-document"));
  await page.waitForSelector(`${input}:not(:disabled)`);
  await page.waitForSelector(
    ".ai-edit-assistant__message--assistant .ai-markdown table"
  );
  assert.equal(
    await page.$eval(
      ".ai-edit-assistant__message--assistant strong",
      (node) => node.textContent
    ),
    "加粗"
  );
  assert.equal(
    await page.$$eval(
      ".ai-edit-assistant__message--assistant [data-latex]",
      (nodes) => nodes.length
    ),
    3
  );
  assert.equal(
    await page.$eval(
      ".ai-edit-assistant__messages",
      (node) => node.scrollWidth <= node.clientWidth + 1
    ),
    true,
    "Markdown must fit the chat panel without horizontal page overflow"
  );
  if (process.env.AI_CHAT_SCREENSHOT) {
    await page.$eval(".ai-edit-assistant__messages", (node) => {
      node.scrollTop = 0;
    });
    await page.screenshot({
      path: process.env.AI_CHAT_SCREENSHOT,
      fullPage: true,
    });
  }
  assert.ok(
    writes.length > messages.get("sse-test").size,
    "Status changes must update the same IDs"
  );
  assert.ok(
    browserRequests.some((url) =>
      url.startsWith(aiUrl + "/api/ai-editor/documents/")
    ),
    "Browser must call AI directly across origins, so CORS preflights are exercised"
  );
  assert.ok(
    browserRequests.every((url) => !/\/(review-cases|html-documents)\//.test(url)),
    "Browser must never call Core chat APIs"
  );
  core.check();
  assert.deepEqual(errors, []);
  process.stdout.write(
    "PASS: Markdown streaming/completion/history, formulas/code/safe content, Redux messages, sync retry across navigation, SSE stop/disconnect, unchanged input styles, persistence/reload, model history, proposal outcomes/read-only history, pagination/load retry, document isolation and abort on switch.\n"
  );
} finally {
  await browser?.close();
  await vite.close();
  await ai.cleanup();
  await core.close();
}
