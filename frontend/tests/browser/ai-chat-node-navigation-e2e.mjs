import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer";
import { createServer } from "vite";

// Use the native React editor: navigation must scroll, expand and
// decorate without changing the exported document or browser selection.
const entry = `
import React from 'react';
import { createRoot } from 'react-dom/client';
import { LunarEditor } from '/src/editor/components';
import '/src/editor/styles/global.scss';
const content = '<div data-type="case_summary">' + Array.from({length: 60}, (_, i) => '<p>Paragraph ' + i + '</p>').join('') + '<p>Navigation target</p></div>';
createRoot(document.querySelector('#editor')).render(React.createElement(LunarEditor, {
  content, sourceVersion: { generation: 1, revision: 1 }, ref: editor => { window.testEditor = editor; },
}));
window.navigate = async () => { window.revealed = await window.testEditor.revealAiEditNode(window.reference); };
document.querySelector('button').onclick = window.navigate;
`;
const vite = await createServer({
  resolve: { alias: { "@": fileURLToPath(new URL("../../src", import.meta.url)) } },
  cacheDir: fileURLToPath(new URL("../../node_modules/.vite-e2e/node-navigation", import.meta.url)),
  root: fileURLToPath(new URL("../..", import.meta.url)),
  configFile: false,
  logLevel: "error",
  esbuild: { jsx: "automatic" },
  optimizeDeps: {
    entries: [],
    include: ["react", "react-dom/client", "react/jsx-runtime"],
  },
  server: { host: "127.0.0.1", port: 0, strictPort: false },
  plugins: [
    {
      name: "node-navigation-fixture",
      resolveId(id) {
        if (id === "/navigation-entry.js") return "\0navigation-entry.js";
      },
      load(id) {
        if (id === "\0navigation-entry.js") return entry;
      },
      configureServer(server) {
        server.middlewares.use(async (req, res, next) => {
          if (req.url !== "/navigation-test") return next();
          res.setHeader("Content-Type", "text/html");
          res.end(
            await server.transformIndexHtml(
              "/navigation-test",
              `
        <style>body{display:flex;gap:24px}button{align-self:flex-start}#editor{width:800px}
        .lunar-editor__document{height:360px!important;overflow:auto!important}p{margin:22px 0}</style>
        <button>定位到节点</button><div id="editor"></div><script type="module" src="/navigation-entry.js"></script>`
            )
          );
        });
      },
    },
  ],
});
let browser;
try {
  await vite.listen();
  browser = await puppeteer.launch({ headless: "shell" });
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (error) => {
    errors.push(error.message);
    console.error(error.message);
  });
  await page.goto(vite.resolvedUrls.local[0] + "navigation-test", {
    waitUntil: "networkidle0",
  });
  await page.waitForSelector(".lunar-editor__document p");
  const accepted = await page.evaluate(async () => {
    const editor = window.testEditor;
    const context = await editor.getAiContext({
      selectionScope: "document",
      includeDocumentEditCandidates: true,
    });
    const candidate = context.value.context.editCandidates.find(
      (item) => item.text === "Navigation target"
    );
    const preview = await editor.previewAiEditProposal(
      {
        protocolVersion: "lunar-ai-edit/v1",
        offsetUnit: "utf16-code-unit",
        requestId: "navigation",
        proposalId: "navigation",
        baseVersion: context.value.baseVersion,
        summary: "Bold target",
        operations: [
          {
            operationId: "bold",
            type: "format_selection",
            target: candidate.target,
            addTags: ["b"],
            removeTags: [],
          },
        ],
      },
      "navigation"
    );
    if (preview.kind !== "previewed") return preview;
    const result = await editor.acceptAiEditPreview();
    window.reference = result.nodeReferences[0];
    window.savedHtml = await editor.getHtml();
    // Reparse mimics saving and reopening, so original source offsets are gone.
    await editor.setSourceInput(window.savedHtml, {
      generation: 2,
      revision: 1,
    });
    return result;
  });
  assert.equal(accepted.kind, "accepted", JSON.stringify(accepted));
  assert.equal(accepted.nodeReferences.length, 1);
  await page.click(".collapse-toggle");
  await page.click("body > button");
  await page.waitForFunction(() => window.revealed === true);
  await page.waitForFunction(
    () => document.querySelector(".lunar-editor__document").scrollTop > 0
  );
  assert.equal(
    await page.$eval(
      ".rich-editor__selection-link-target",
      (node) => node.textContent
    ),
    "Navigation target"
  );
  assert.equal(
    await page.$eval(".collapse-toggle", (button) =>
      button.getAttribute("aria-expanded")
    ),
    "true"
  );
  assert.equal(await page.evaluate(() => getSelection()?.toString()), "");
  assert.equal(
    await page.evaluate(
      async () => (await window.testEditor.getHtml()) === window.savedHtml
    ),
    true
  );
  await page.waitForFunction(
    () => !document.querySelector(".rich-editor__selection-link-target")
  );
  await page.evaluate(async () => {
    await window.testEditor.setSourceInput("<p>Other content</p>", {
      generation: 3,
      revision: 1,
    });
    window.revealed = undefined;
  });
  await page.click("body > button");
  await page.waitForFunction(() => window.revealed === false);
  assert.deepEqual(errors, []);
  console.log(
    "PASS: accepted-node navigation survives reparse, expands, scrolls and briefly highlights without editing or selecting; deleted nodes fail closed."
  );
} finally {
  await browser?.close();
  await vite.close();
}
