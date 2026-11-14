import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer";
import { createServer } from "vite";

const documentId = "ai-e2e-document";
const htmlFileId = "ai-e2e-html";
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
  "</body>",
  "</html>",
].join("");

function jsonResponse(body) {
  return {
    status: 200,
    contentType: "application/json",
    headers: {
      "access-control-allow-origin": "*",
      "access-control-allow-methods": "GET,POST,OPTIONS",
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
  const selectedText = await page.evaluate((start, end) => {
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
  }, startText, endText);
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
    '[data-testid="ai-editor-instruction"]',
  );
  await textarea.click();
  await textarea.type(instruction);
  await page.keyboard.press("Enter");
  await page.waitForSelector('[data-testid="ai-editor-preview"]');
}

async function readSourceHtml(page) {
  // Read through the public UI; native React refs are no longer DOM methods.
  // These small fixtures fit in CodeMirror's rendered viewport.
  await page.evaluate(() => {
    const raw = [...document.querySelectorAll('.wt-tab-bar-item')].find(item => item.textContent === 'Raw Editor');
    if (!raw) throw new Error('Raw Editor tab is unavailable.');
    raw.click();
  });
  await page.waitForFunction(() => document.querySelector('.html-editor__code.html-editor__pane--active .cm-line') && !document.querySelector('.html-editor__loading'));
  const html = await page.$$eval('.html-editor__code .cm-line', lines => lines.map(line => line.textContent).join('\n'));
  await page.evaluate(() => {
    [...document.querySelectorAll('.wt-tab-bar-item')].find(item => item.textContent === 'Rich Text Editor')?.click();
  });
  await page.waitForSelector('.html-editor__lunar.html-editor__pane--active');
  return html;
}

async function waitForEditorText(page, expectedText) {
  await page.waitForFunction(
    (text) => document.querySelector(".ProseMirror")?.textContent?.includes(text),
    {},
    expectedText,
  );
}

const vite = await createServer({
  configFile: fileURLToPath(new URL("../vite.config.ts", import.meta.url)),
  logLevel: "error",
  server: { host: "127.0.0.1", port: 0 },
});
let browser;
let aiRequestCount = 0;

try {
  await vite.listen();
  const pageUrl = vite.resolvedUrls?.local[0];
  if (!pageUrl) {
    throw new Error("Vite did not expose a local URL.");
  }

  browser = await puppeteer.launch({
    headless: "shell",
    timeout: 120_000,
  });
  const page = await browser.newPage();
  page.setDefaultNavigationTimeout(120_000);
  page.setDefaultTimeout(120_000);
  page.on("console", (message) => {
    if (message.type() === "error") {
      process.stderr.write(`[browser] ${message.text()}\n`);
    }
  });
  await page.setRequestInterception(true);
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (request.method() === "OPTIONS") {
      void request.respond(jsonResponse({}));
      return;
    }
    if (
      url.origin === "http://127.0.0.1:8000" &&
      url.pathname === `/api/review-cases/${documentId}`
    ) {
      void request.respond(
        jsonResponse({
          review_case_id: documentId,
          pdf_file_id: "ai-e2e-pdf",
          html_file_id: htmlFileId,
          pdf_filename: "ai-e2e.pdf",
          html_filename: "ai-e2e.html",
          created_at: "2026-08-17T00:00:00Z",
          update_at: "2026-08-17T00:00:00Z",
        }),
      );
      return;
    }
    if (
      url.origin === "http://127.0.0.1:8000" &&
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
      url.origin === "http://127.0.0.1:8001" &&
      url.pathname === "/api/ai-editor/chat"
    ) {
      const body = JSON.parse(request.postData() || "null");
      assert.equal(body.protocolVersion, "lunar-ai-edit/v1");
      assert.equal(body.offsetUnit, "utf16-code-unit");
       const selection = body.context.selection;
       const isBlockRange = selection.kind === "multi_block_text";
       const isCandidateEdit = selection.kind === "none";
       const isBatchReplace =
         isCandidateEdit &&
         body.instruction === "Replace prepared by with issued by.";
       assert.deepEqual(
         body.allowedOperations,
         isBlockRange ? ["replace_block_range"] : ["replace_text"],
       );
      assert.equal(body.documentId, documentId);
       assert.equal(
         body.contextScope,
         "full-document",
       );
       assert.equal(
         body.context.budget.maxContentCharacters,
         100_000,
       );
      assert.equal(body.context.budget.truncated, false);
       assert.ok(selection.kind === "text" || isBlockRange || isCandidateEdit);
       const candidate = isCandidateEdit && !isBatchReplace
         ? body.context.editCandidates.find((value) => value.text.startsWith("Keep"))
         : undefined;
       if (isCandidateEdit && !isBatchReplace) {
         assert.ok(
           candidate,
           `Keep candidate missing on request ${aiRequestCount}: ${JSON.stringify(
             body.context.editCandidates.map((value) => value.text),
           )}`,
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
           "Replace Beta with Gamma.",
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
           "Replace Gamma with Delta.",
          );
         assert.deepEqual(body.conversation.exchanges[1].edit, {
           before: "Gamma",
           after: "Delta",
         });
       }
       if (aiRequestCount === 3) {
         assert.equal(body.conversation.exchanges[2].outcome, "rejected");
         assert.equal(
           body.conversation.exchanges[2].instruction,
           "Replace Gamma with Delta.",
         );
         assert.equal(
           target.expectedText,
           "has the first meaning;\n“breach of development controls”",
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
         void request.respond(
           jsonResponse({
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
           }),
         );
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
      void request.respond(
        jsonResponse({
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
        }),
      );
      return;
    }
    void request.continue();
  });

  await page.goto(`${pageUrl}html-detail/${documentId}`, {
    // Vite keeps its HMR connection open, so networkidle0 never becomes a
    // reliable readiness signal. The product boundary is ready when the
    // projected ProseMirror content appears below.
    waitUntil: "domcontentloaded",
  });
  await waitForEditorText(page, "Alpha Beta Omega");

  await selectEditorText(page, "Beta");
  await submitInstruction(page, "Replace Beta with Gamma.");
  assert.equal(await page.$('[data-testid="ai-editor-context-scope"]'), null);
  assert.match(
    await page.$eval(
      ".ai-edit-assistant__context-budget",
      (element) => element.textContent || "",
    ),
    /上下文 .+\/100\.0K/,
  );
   await page.click('[data-testid="ai-editor-accept"]');
  await waitForEditorText(page, "Alpha Gamma Omega");
  assert.match(await readSourceHtml(page), /Alpha Gamma Omega/);

  await page.click(".ProseMirror");
  await page.keyboard.down("Control");
  await page.keyboard.press("z");
  await page.keyboard.up("Control");
  await waitForEditorText(page, "Alpha Beta Omega");
  assert.match(await readSourceHtml(page), /Alpha Beta Omega/);

  await page.keyboard.down("Control");
  await page.keyboard.down("Shift");
  await page.keyboard.press("z");
  await page.keyboard.up("Shift");
  await page.keyboard.up("Control");
  await waitForEditorText(page, "Alpha Gamma Omega");

  await selectEditorText(page, "Gamma");
  await submitInstruction(page, "Replace Gamma with Delta.");
   await page.click('[data-testid="ai-editor-reject"]');
   await page.waitForFunction(
     () => !document.querySelector('[data-testid="ai-editor-preview"]'),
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
    (element) => element.disabled,
   );
   assert.equal(acceptDisabled, true);
   assert.equal(aiRequestCount, 3);

   await page.click('[data-testid="ai-editor-reject"]');
   await page.waitForFunction(
     () => !document.querySelector('[data-testid="ai-editor-preview"]'),
   );
   await selectEditorTextRange(
     page,
     "has the first meaning;",
     "“breach of development controls”",
   );
   await submitInstruction(page, "Delete the selected definition range.");
   await page.click('[data-testid="ai-editor-accept"]');
   await waitForEditorText(
     page,
     "“advertisement”  has the second meaning;",
   );
   let html = await readSourceHtml(page);
   assert.match(html, /id="definition-1"/);
   assert.doesNotMatch(html, /id="definition-2"/);
   assert.match(html, /id="definition-keep"/);

   await page.click(".ProseMirror");
   await page.keyboard.down("Control");
   await page.keyboard.press("z");
   await page.keyboard.up("Control");
   await waitForEditorText(
     page,
     "“breach of development controls” has the second meaning;",
   );
   html = await readSourceHtml(page);
   assert.match(html, /id="definition-2"/);

   await page.keyboard.down("Control");
   await page.keyboard.down("Shift");
   await page.keyboard.press("z");
   await page.keyboard.up("Shift");
   await page.keyboard.up("Control");
   await waitForEditorText(
     page,
     "“advertisement”  has the second meaning;",
   );
    assert.equal(aiRequestCount, 4);

    await placeEditorCaretAtText(page, "Keep");
    await submitInstruction(page, "Replace Keep with Retain.");
    await page.click('[data-testid="ai-editor-accept"]');
    await waitForEditorText(page, "Retain!");
    html = await readSourceHtml(page);
    assert.match(html, /id="definition-keep">Retain!/);
    assert.equal(aiRequestCount, 5);

    await placeEditorCaretAtText(page, "prepared by");
    await submitInstruction(
      page,
      "Replace prepared by with issued by.",
    );
    assert.match(
      await page.$eval(
        '[data-testid="ai-editor-preview"]',
        (element) => element.textContent || "",
      ),
      /共 3 处/,
    );
    assert.equal(
      await page.$$eval(
        ".ai-edit-assistant__change",
        (elements) => elements.length,
      ),
      3,
    );
    await page.click('[data-testid="ai-editor-accept"]');
    await waitForEditorText(page, "issued by the Commission");
    html = await readSourceHtml(page);
    assert.equal((html.match(/issued by/g) || []).length, 3);
    assert.doesNotMatch(html, /prepared by/);

    await page.click(".ProseMirror");
    await page.keyboard.down("Control");
    await page.keyboard.press("z");
    await page.keyboard.up("Control");
    await waitForEditorText(page, "prepared by the Commission");
    html = await readSourceHtml(page);
    assert.equal((html.match(/prepared by/g) || []).length, 3);
    assert.doesNotMatch(html, /issued by/);
    assert.equal(aiRequestCount, 6);

  process.stdout.write(
     "AI editor browser E2E passed: bounded context/history, preview, accept, source export, undo/redo, reject, stale protection, sibling-list block replacement, no-selection targeting, and atomic full-document batch replacement.\n",
  );
} finally {
  await browser?.close();
  await vite.close();
}
