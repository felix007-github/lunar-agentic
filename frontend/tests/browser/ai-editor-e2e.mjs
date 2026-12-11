import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import puppeteer from "puppeteer";
import { createServer } from "vite";
import { mockedEditLease } from "./fixtures/edit-lease.fixture.mjs";
import { freeFixturePort, startLunarApiFixture } from "./fixtures/lunar-api-fixture.mjs";
import { startCoreFixture } from "./fixtures/orchestrator-fixture.mjs";

const documentId = "ai-e2e-document";
const htmlFileId = "ai-e2e-html";
let htmlVersion = "0".repeat(32);
const sourceHtml = [
  "<!doctype html>",
  "<html>",
  "<head><title>AI editor E2E</title></head>",
  '<body><p id="paragraph-1">Alpha Beta Omega</p>',
  '<ul id="definitions">',
  '<li id="definition-1">“advertisement” has the first meaning;</li>',
  '<li id="definition-2">“breach of development controls” has the second meaning;</li>',
  '<li id="definition-keep">Keep</li>',
  "</ul>",
  '<p id="batch-1">prepared by the Commission</p>',
  '<p id="batch-2">This was prepared by the Council and prepared by the Board</p>',
  '<h2 id="structural-title">Report anchor</h2>',
  '<table id="structural-table"><tbody><tr><td><p>Structural cell</p></td></tr></tbody></table>',
  "</body>",
  "</html>",
].join("");

function jsonResponse(body) {
  return {
    status: 200,
    contentType: "application/json",
    headers: {
      "access-control-allow-origin": "*",
      "access-control-allow-methods": "GET,POST,PUT,OPTIONS",
      "access-control-allow-headers": "content-type",
    },
    body: JSON.stringify(body),
  };
}

async function selectEditorText(page, expectedText) {
  const selected = await page.evaluate((text) => {
    const root = document.querySelector(".ProseMirror");
    if (!(root instanceof HTMLElement)) {
      return false;
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node) {
      const value = node.nodeValue || "";
      const index = value.indexOf(text);
      if (index >= 0) {
        const range = document.createRange();
        range.setStart(node, index);
        range.setEnd(node, index + text.length);
        const selection = window.getSelection();
        selection?.removeAllRanges();
        selection?.addRange(range);
        root.focus();
        document.dispatchEvent(new Event("selectionchange", { bubbles: true }));
        root.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
        return selection?.toString() === text;
      }
      node = walker.nextNode();
    }
    return false;
  }, expectedText);
  assert.equal(selected, true, `Unable to select ${expectedText}.`);
  await new Promise((resolve) => setTimeout(resolve, 50));
}

async function selectEditorTextRange(page, startText, endText) {
  const selectedText = await page.evaluate(
    (start, end) => {
      const root = document.querySelector(".ProseMirror");
      if (!(root instanceof HTMLElement)) {
        return undefined;
      }
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let startNode;
      let startOffset = -1;
      let endNode;
      let endOffset = -1;
      let node = walker.nextNode();
      while (node) {
        const value = node.nodeValue || "";
        if (!startNode) {
          const index = value.indexOf(start);
          if (index >= 0) {
            startNode = node;
            startOffset = index;
          }
        }
        const index = value.indexOf(end);
        if (startNode && index >= 0) {
          endNode = node;
          endOffset = index + end.length;
          break;
        }
        node = walker.nextNode();
      }
      if (!startNode || !endNode || startOffset < 0 || endOffset < 0) {
        return undefined;
      }
      const range = document.createRange();
      range.setStart(startNode, startOffset);
      range.setEnd(endNode, endOffset);
      const selection = window.getSelection();
      selection?.removeAllRanges();
      selection?.addRange(range);
      root.focus();
      document.dispatchEvent(new Event("selectionchange", { bubbles: true }));
      root.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
      return selection?.toString();
    },
    startText,
    endText
  );
  assert.ok(selectedText?.startsWith(startText));
  assert.ok(selectedText?.endsWith(endText));
  await new Promise((resolve) => setTimeout(resolve, 50));
}

async function placeEditorCaretAtText(page, expectedText) {
  const placed = await page.evaluate((text) => {
    const root = document.querySelector(".ProseMirror");
    if (!(root instanceof HTMLElement)) {
      return false;
    }
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let node = walker.nextNode();
    while (node && !node.nodeValue?.includes(text)) {
      node = walker.nextNode();
    }
    if (!node) {
      return false;
    }
    const range = document.createRange();
    range.setStart(node, node.nodeValue?.indexOf(text) || 0);
    range.collapse(true);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    root.focus();
    document.dispatchEvent(new Event("selectionchange", { bubbles: true }));
    return true;
  }, expectedText);
  assert.equal(placed, true, `Unable to place caret at ${expectedText}.`);
  await new Promise((resolve) => setTimeout(resolve, 50));
}

async function submitInstruction(page, instruction) {
  const textarea = await page.waitForSelector(
    '[data-testid="ai-editor-instruction"]:not(:disabled)'
  );
  process.stdout.write(`Editor scenario: ${instruction}\n`);
  await textarea.click();
  await textarea.type(instruction);
  await page.keyboard.press("Enter");
  try {
    await page.waitForSelector('[data-testid="ai-editor-preview"]');
  } catch (error) {
    throw new Error(
      `Preview failed: ${await page.evaluate(() => document.body.innerText)}`,
      { cause: error }
    );
  }
}

async function readSourceHtml(page) {
  // Read through the public UI; native React refs are no longer DOM methods.
  // These small fixtures fit in CodeMirror's rendered viewport.
  await page.waitForSelector('[data-testid="ai-editor-preview"]', {
    hidden: true,
  });
  await page.waitForSelector(
    '[data-testid="ai-editor-instruction"]:not(:disabled)'
  );
  await page.waitForSelector(
    '#document-editor-view-tabs[aria-disabled="false"]'
  );
  await page.evaluate(() => {
    const raw = [...document.querySelectorAll(".wt-tab-bar-item")].find(
      (item) => item.textContent === "Raw Editor"
    );
    if (!raw) throw new Error("Raw Editor tab is unavailable.");
    raw.click();
  });
  try {
    await page.waitForFunction(
      () =>
        document.querySelector(
          ".html-editor__code.html-editor__pane--active .cm-line"
        ) && !document.querySelector(".html-editor__loading")
    );
  } catch (error) {
    throw new Error(
      `Raw editor unavailable: ${await page.evaluate(() =>
        JSON.stringify({
          panes: [...document.querySelectorAll(".html-editor__pane")].map(
            (el) => ({ class: el.className, html: el.innerHTML.slice(0, 1500) })
          ),
          tabs: document.querySelector("#document-editor-view-tabs")?.outerHTML,
        })
      )}`,
      { cause: error }
    );
  }
  const html = await page.$$eval(".html-editor__code .cm-line", (lines) =>
    lines.map((line) => line.textContent).join("\n")
  );
  await page.evaluate(() => {
    [...document.querySelectorAll(".wt-tab-bar-item")]
      .find((item) => item.textContent === "Rich Text Editor")
      ?.click();
  });
  await page.waitForSelector(".html-editor__lunar.html-editor__pane--active");
  await page.waitForSelector('#document-editor-view-tabs[aria-busy="false"]');
  return html;
}

async function clickHistory(page, label) {
  process.stdout.write(`Editor history: ${label}\n`);
  await page.waitForFunction(
    (value) => {
      const button = document.querySelector(`[aria-label="${value}"]`);
      return button && !button.disabled;
    },
    {},
    label
  );
  await page.click(`[aria-label="${label}"]`);
}

async function waitForEditorText(page, expectedText) {
  try {
    await page.waitForFunction(
      text => document.querySelector(".ProseMirror")?.textContent?.includes(text), {}, expectedText,
    );
  } catch (error) {
    const directory = new URL('../../.cache/studio/', import.meta.url); mkdirSync(directory, { recursive: true });
    await page.screenshot({ path: fileURLToPath(new URL('ai-editor-failure.png', directory)), fullPage: true });
    const state = await page.evaluate(() => ({
      editor: document.querySelector('.ProseMirror')?.innerHTML.slice(0, 1600),
      alert: document.querySelector('.html-editor__source-alert')?.textContent,
      history: [...document.querySelectorAll('[aria-label="Undo"], [aria-label="Redo"]')].map(button => ({
        html: button.outerHTML, rectangle: button.getBoundingClientRect().toJSON(),
      })),
    }));
    throw new Error(`Editor did not reach ${JSON.stringify(expectedText)}: ${JSON.stringify(state)}`, { cause: error });
  }
}

const savedDocuments = [];
let aiRequestCount = 0;
const core = await startCoreFixture(async (body, res) => {
  const respond = (value) => {
    const payload = { ...value };
    delete payload.protocolVersion;
    delete payload.offsetUnit;
    delete payload.requestId;
    res.end(JSON.stringify({ type: "result", payload }) + "\n");
  };
  if (body.requestMode === "scope-resolution") {
    respond({
      kind: "scope-resolution",
      scope: body.context.selection.kind === "none" || body.instruction === "Delete the table below this heading." ? "document" : "selection",
      summary: "Controlled editor test scope",
    });
    return;
  }
  assert.equal(body.protocolVersion, "lunar-ai-edit/v1");
  assert.equal(body.offsetUnit, "utf16-code-unit");
  if (body.instruction === "Delete the table below this heading.") {
    const nodes = body.context.nodeCandidates;
    const heading = nodes.find(node => node.selected && node.text === "Report anchor");
    const table = nodes.find(node => node.tagName === "table" && node.order > heading?.order);
    assert.ok(heading, "The reference heading must remain available after composer focus.");
    assert.ok(table, "The table after the reference heading must have a trusted target.");
    assert.ok(body.allowedOperations.includes("edit_node"));
    aiRequestCount += 1;
    respond({ kind: "proposal", proposal: {
      protocolVersion: body.protocolVersion, offsetUnit: body.offsetUnit,
      requestId: body.requestId, proposalId: "structural-proposal", baseVersion: body.baseVersion,
      summary: "Delete the table after Report anchor.",
      operations: [{ operationId: "structural-operation", type: "edit_node", action: "delete", target: table.target }],
    } });
    return;
  }
  const selection = body.context.selection;
  const isBlockRange = selection.kind === "multi_block_text";
  const isCandidateEdit = selection.kind === "none";
  const isBatchReplace =
    isCandidateEdit &&
    body.instruction === "Replace prepared by with issued by.";
  assert.deepEqual(
    body.allowedOperations,
    [...(isBlockRange
      ? ["replace_block_range"]
      : isCandidateEdit
      ? ["replace_text", "format_selection", "upsert_summary"]
      : ["replace_text", "format_selection", "insert_math"]), ...(body.context.nodeCandidates?.length ? ["edit_node"] : [])]
  );
  assert.equal(body.documentId, documentId);
  assert.equal(body.contextScope, "full-document");
  assert.equal(body.context.budget.maxContentCharacters, 100_000);
  assert.equal(body.context.budget.truncated, false);
  assert.ok(selection.kind === "text" || isBlockRange || isCandidateEdit);
  const candidate =
    isCandidateEdit && !isBatchReplace
      ? body.context.editCandidates.find((value) =>
          value.text.startsWith("Keep")
        )
      : undefined;
  if (isCandidateEdit && !isBatchReplace) {
    assert.ok(
      candidate,
      `Keep candidate missing on request ${aiRequestCount}: ${JSON.stringify(
        body.context.editCandidates.map((value) => value.text)
      )}`
    );
  }
  if (isCandidateEdit) {
    assert.equal(body.context.editCandidatesTruncated, false);
  }
  const target = isCandidateEdit
    ? candidate?.target
    : isBlockRange
    ? selection.target
    : selection.range;
  if (aiRequestCount === 0) {
    assert.deepEqual(body.conversation, {
      exchanges: [],
      truncated: false,
    });
  } else {
    assert.equal(body.conversation.exchanges[0].outcome, "accepted");
    assert.equal(
      body.conversation.exchanges[0].instruction,
      "Replace Beta with Gamma."
    );
    assert.deepEqual(body.conversation.exchanges[0].edit, {
      before: "Beta",
      after: "Gamma",
    });
  }
  if (aiRequestCount === 2) {
    assert.equal(body.conversation.exchanges[1].outcome, "rejected");
    assert.equal(
      body.conversation.exchanges[1].instruction,
      "Replace Gamma with Delta."
    );
    assert.deepEqual(body.conversation.exchanges[1].edit, {
      before: "Gamma",
      after: "Delta",
    });
  }
  if (aiRequestCount === 3) {
    assert.equal(body.conversation.exchanges.length, 2, "Obsolete previews are excluded from model history");
    assert.equal([...core.messages.get(documentId).values()].filter(message => message.status === "obsolete").length, 1);
    assert.equal(
      target.expectedText,
      "has the first meaning;\n“breach of development controls”"
    );
  }
  if (isBatchReplace) {
    const matchText = "prepared by";
    const replacementText = "issued by";
    const operations = [];
    for (const editCandidate of body.context.editCandidates) {
      let searchFrom = 0;
      while (searchFrom <= editCandidate.text.length - matchText.length) {
        const relativeFrom = editCandidate.text.indexOf(matchText, searchFrom);
        if (relativeFrom < 0) {
          break;
        }
        const from = editCandidate.target.from + relativeFrom;
        operations.push({
          operationId: `operation-${aiRequestCount}-${operations.length}`,
          type: "replace_text",
          target: {
            sourceKey: editCandidate.target.sourceKey,
            from,
            to: from + matchText.length,
            expectedText: matchText,
          },
          value: replacementText,
        });
        searchFrom = relativeFrom + matchText.length;
      }
    }
    assert.equal(operations.length, 3);
    const requestNumber = aiRequestCount;
    aiRequestCount += 1;
    respond({
      kind: "proposal",
      protocolVersion: body.protocolVersion,
      offsetUnit: body.offsetUnit,
      requestId: body.requestId,
      proposal: {
        protocolVersion: body.protocolVersion,
        offsetUnit: body.offsetUnit,
        requestId: body.requestId,
        proposalId: `proposal-${requestNumber}`,
        baseVersion: body.baseVersion,
        summary: "Replace prepared by with issued by throughout the document",
        operations,
      },
    });
    return;
  }
  const requestNumber = aiRequestCount;
  aiRequestCount += 1;
  const value = isCandidateEdit
    ? "Retain!"
    : isBlockRange
    ? ""
    : target.expectedText === "Beta"
    ? "Gamma"
    : "Delta";
  respond({
    kind: "proposal",
    protocolVersion: body.protocolVersion,
    offsetUnit: body.offsetUnit,
    requestId: body.requestId,
    proposal: {
      protocolVersion: body.protocolVersion,
      offsetUnit: body.offsetUnit,
      requestId: body.requestId,
      proposalId: `proposal-${requestNumber}`,
      baseVersion: body.baseVersion,
      summary: `Replace ${target.expectedText} with ${value}`,
      operations: [
        {
          operationId: `operation-${requestNumber}`,
          type: isBlockRange ? "replace_block_range" : "replace_text",
          target,
          value,
        },
      ],
    },
  });
  return;
});
let ai;
const apiPort = await freeFixturePort();
const vite = await createServer({
  cacheDir: fileURLToPath(new URL("../../node_modules/.vite-e2e/ai-editor", import.meta.url)),
  configFile: fileURLToPath(new URL("../../vite.config.ts", import.meta.url)),
  logLevel: "error",
  define: {
    "import.meta.env.VITE_API_URL": JSON.stringify("/api"),
    "import.meta.env.VITE_CORE_API_URL": JSON.stringify("/api"),
    "import.meta.env.VITE_AI_EDITOR_ENDPOINT": "window.e2eAiEndpoint",
    "import.meta.env.VITE_AI_RETRIEVAL_ENDPOINT":
      JSON.stringify("/unused-retrieval"),
  },
  // This isolated harness uses Vite's actual URL, independent of the product's fixed port.
  server: { host: "127.0.0.1", port: 0, strictPort: false,
    proxy: { "/api": { target: `http://127.0.0.1:${apiPort}`, changeOrigin: true } } },
});
let browser;

try {
  await vite.listen();
  const pageUrl = vite.resolvedUrls?.local[0];
  if (!pageUrl) {
    throw new Error("Vite did not expose a local URL.");
  }

  ai = await startLunarApiFixture({
    mode: "studio", origin: new URL(pageUrl).origin, providerUrl: core.url,
    port: apiPort, legacyChat: true,
  });
  browser = await puppeteer.launch({
    headless: "shell",
    timeout: 120_000,
  });
  const page = await browser.newPage();
  await ai.authenticatePage(page);
  await page.evaluateOnNewDocument((endpoint) => {
    window.e2eAiEndpoint = endpoint;
  }, ai.url + "/api/ai-editor/chat");
  page.setDefaultNavigationTimeout(120_000);
  page.setDefaultTimeout(30_000);
  page.on("console", (message) => {
    if (message.type() === "error") {
      process.stderr.write(`[browser] ${message.text()}\n`);
    }
  });
  page.on('response', async response => {
    if(response.url().includes('/api/ai-editor/chat')) {
      const body=await response.text().catch(()=> '');
      if(body.includes('violates the protocol')) process.stderr.write(`AI response diagnostic: ${body.slice(-4000)}\n`);
    }
  });
  await page.setRequestInterception(true);
  page.on("request", (request) => {
    const url = new URL(request.url());
    const documentOrigin = new URL(pageUrl).origin;
    const lease = url.origin === documentOrigin && mockedEditLease(request);
    if (lease?.id === documentId) return void lease.respond(htmlVersion, ai.user.displayName);
    if (
      request.method() === "OPTIONS" &&
      url.origin === documentOrigin
    ) {
      void request.respond(jsonResponse({}));
      return;
    }
    if (
      url.origin === documentOrigin &&
      url.pathname === `/api/review-cases/${documentId}`
    ) {
      void request.respond(
        jsonResponse({
          review_case_id: documentId,
          pdf_file_id: "ai-e2e-pdf",
          html_file_id: htmlFileId,
          html_version: htmlVersion,
          html: sourceHtml,
          pdf_filename: "ai-e2e.pdf",
          html_filename: "ai-e2e.html",
          created_at: "2026-08-17T00:00:00Z",
          update_at: "2026-08-17T00:00:00Z",
        })
      );
      return;
    }
    if (
      url.origin === documentOrigin &&
      url.pathname === `/api/files/${htmlFileId}/download`
    ) {
      void request.respond({
        status: 200,
        contentType: "text/html; charset=utf-8",
        headers: { "access-control-allow-origin": "*" },
        body: sourceHtml,
      });
      return;
    }
    if (
      url.origin === documentOrigin &&
      url.pathname === `/api/review-cases/${documentId}/html` &&
      request.method() === "PUT"
    ) {
      const payload = JSON.parse(request.postData());
      assert.equal(payload.expected_version, htmlVersion);
      savedDocuments.push(payload.html);
      htmlVersion = String(savedDocuments.length).padStart(32, "0");
      void request.respond(jsonResponse({ review_case_id: documentId, html_version: htmlVersion, html: payload.html }));
      return;
    }
    if (url.origin === documentOrigin && /^\/api\/(?:files|review-cases)(?:\/|$)/.test(url.pathname)) {
      void request.respond({
        ...jsonResponse({ error: "Unexpected Core test request" }),
        status: 500,
      });
      return;
    }
    void request.continue();
  });

  await page.goto(`${pageUrl}human-loop/${documentId}`, {
    // Vite keeps its HMR connection open, so networkidle0 never becomes a
    // reliable readiness signal. The product boundary is ready when the
    // projected ProseMirror content appears below.
    waitUntil: "domcontentloaded",
  });
  await page.waitForSelector('.ProseMirror[contenteditable="true"]');
  await waitForEditorText(page, "Alpha Beta Omega");

  await selectEditorText(page, "Beta");
  await submitInstruction(page, "Replace Beta with Gamma.");
  assert.equal(await page.$('[data-testid="ai-editor-context-scope"]'), null);
  assert.match(
    await page.$eval(
      ".ai-edit-assistant__context-budget",
      (element) => element.textContent || ""
    ),
    /上下文 .+\/100\.0K/
  );
  await page.click('[data-testid="ai-editor-accept"]');
  await waitForEditorText(page, "Alpha Gamma Omega");
  assert.match(await readSourceHtml(page), /Alpha Gamma Omega/);
  await page.click('[title="Save HTML"]');
  await page.waitForFunction(() =>
    document.body.textContent.includes("HTML saved.")
  );
  assert.equal(savedDocuments.length, 1);
  assert.match(savedDocuments[0], /Alpha Gamma Omega/);
  await page.waitForFunction(() => ![...document.querySelectorAll('wt-notification')].some(element =>
    element.textContent.includes('HTML saved.')), { timeout: 8000 });

  await page.click(".ProseMirror");
  await clickHistory(page, "Undo");
  await waitForEditorText(page, "Alpha Beta Omega");
  assert.match(await readSourceHtml(page), /Alpha Beta Omega/);

  await clickHistory(page, "Redo");
  await waitForEditorText(page, "Alpha Gamma Omega");

  await selectEditorText(page, "Gamma");
  await submitInstruction(page, "Replace Gamma with Delta.");
  await page.click('[data-testid="ai-editor-reject"]');
  await page.waitForFunction(
    () => !document.querySelector('[data-testid="ai-editor-preview"]')
  );
  assert.match(await readSourceHtml(page), /Alpha Gamma Omega/);

  await selectEditorText(page, "Gamma");
  await submitInstruction(page, "Replace Gamma with Delta.");
  await page.evaluate(() => {
    const root = document.querySelector(".ProseMirror");
    if (!(root instanceof HTMLElement)) {
      throw new Error("ProseMirror root is unavailable.");
    }
    const range = document.createRange();
    range.selectNodeContents(root);
    range.collapse(false);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    root.focus();
    document.dispatchEvent(new Event("selectionchange", { bubbles: true }));
  });
  await page.keyboard.type("!");
  await page.waitForSelector('[data-testid="ai-editor-preview-stale"]');
  const acceptDisabled = await page.$eval(
    '[data-testid="ai-editor-accept"]',
    (element) => element.disabled
  );
  assert.equal(acceptDisabled, true);
  assert.equal(aiRequestCount, 3);

  await page.click('[data-testid="ai-editor-reject"]');
  await page.waitForFunction(
    () => !document.querySelector('[data-testid="ai-editor-preview"]')
  );
  await selectEditorTextRange(
    page,
    "has the first meaning;",
    "“breach of development controls”"
  );
  await submitInstruction(page, "Delete the selected definition range.");
  await page.click('[data-testid="ai-editor-accept"]');
  await waitForEditorText(page, "“advertisement”  has the second meaning;");
  let html = await readSourceHtml(page);
  assert.match(html, /id="definition-1"/);
  assert.doesNotMatch(html, /id="definition-2"/);
  assert.match(html, /id="definition-keep"/);

  await page.click(".ProseMirror");
  await clickHistory(page, "Undo");
  await waitForEditorText(
    page,
    "“breach of development controls” has the second meaning;"
  );
  html = await readSourceHtml(page);
  assert.match(html, /id="definition-2"/);

  await clickHistory(page, "Redo");
  await waitForEditorText(page, "“advertisement”  has the second meaning;");
  assert.equal(aiRequestCount, 4);

  await placeEditorCaretAtText(page, "Keep");
  await submitInstruction(page, "Replace Keep with Retain.");
  await page.click('[data-testid="ai-editor-accept"]');
  await waitForEditorText(page, "Retain!");
  html = await readSourceHtml(page);
  assert.match(html, /id="definition-keep">Retain!/);
  assert.equal(aiRequestCount, 5);

  await placeEditorCaretAtText(page, "prepared by");
  await submitInstruction(page, "Replace prepared by with issued by.");
  assert.match(
    await page.$eval(
      '[data-testid="ai-editor-preview"]',
      (element) => element.textContent || ""
    ),
    /共 3 处/
  );
  assert.equal(
    await page.$$eval(
      ".ai-edit-assistant__change",
      (elements) => elements.length
    ),
    3
  );
  await page.click('[data-testid="ai-editor-accept"]');
  await waitForEditorText(page, "issued by the Commission");
  html = await readSourceHtml(page);
  assert.equal((html.match(/issued by/g) || []).length, 3);
  assert.doesNotMatch(html, /prepared by/);

  await page.click(".ProseMirror");
  await clickHistory(page, "Undo");
  await waitForEditorText(page, "prepared by the Commission");
  html = await readSourceHtml(page);
  assert.equal((html.match(/prepared by/g) || []).length, 3);
  assert.doesNotMatch(html, /issued by/);
  assert.equal(aiRequestCount, 6);

  await selectEditorText(page, "Report anchor");
  await submitInstruction(page, "Delete the table below this heading.");
  assert.equal(await page.$$eval('.ProseMirror table', nodes => nodes.length), 1);
  await page.click('[data-testid="ai-editor-accept"]');
  await page.waitForFunction(() => !document.querySelector('.ProseMirror table'));
  html = await readSourceHtml(page);
  assert.doesNotMatch(html, /<table/);
  assert.match(html, /Report anchor/);
  await clickHistory(page, "Undo");
  await waitForEditorText(page, "Structural cell");
  await clickHistory(page, "Redo");
  await page.waitForFunction(() => !document.querySelector('.ProseMirror table'));
  assert.equal(aiRequestCount, 7);

  process.stdout.write(
    "AI editor browser E2E passed: bounded context/history, preview, accept, source export/save, undo/redo, reject, stale protection, sibling-list block replacement, no-selection targeting, atomic full-document batch replacement, and generic table deletion relative to a selected heading.\n"
  );
} finally {
  await browser?.close();
  await vite.close();
  await ai?.cleanup();
  await core.close();
  core.check();
}
