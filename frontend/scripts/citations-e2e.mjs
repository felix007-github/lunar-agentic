import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createServer as createHttpServer } from "node:http";
import { createServer as createNetServer } from "node:net";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import puppeteer from "puppeteer";
import { stopFixtureProcess } from "./lunar-api-fixture.mjs";

const frontend = fileURLToPath(new URL("..", import.meta.url));
const service = fileURLToPath(
  new URL("../../services/lunar-api/", import.meta.url)
);
const directory = fileURLToPath(
  new URL(`../../.codex-temp/citations-e2e/${randomUUID()}/`, import.meta.url)
);
mkdirSync(directory, { recursive: true });
async function freePort() {
  const server = createNetServer();
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  await new Promise((resolve) => server.close(resolve));
  return port;
}
const apiPort = await freePort();
let trapRequests = 0;
const trap = createHttpServer((_request, response) => {
  trapRequests++;
  response.end("unexpected");
});
await new Promise((resolve) => trap.listen(0, "127.0.0.1", resolve));
const trapUrl = `http://127.0.0.1:${trap.address().port}`;
const vite = await createServer({
  root: frontend,
  cacheDir: frontend + "/node_modules/.vite-e2e/citations",
  server: {
    host: "127.0.0.1",
    port: 0,
    strictPort: false,
    proxy: {
      "/api": { target: `http://127.0.0.1:${apiPort}`, changeOrigin: true },
    },
  },
});
let backend,
  browser,
  logs = "";
const errors = [];
try {
  await vite.listen();
  const ui = new URL(vite.resolvedUrls.local[0]).origin;
  const uiPort = new URL(ui).port;
  async function startBackend() {
    const python =
      service +
      (process.platform === "win32"
        ? ".venv/Scripts/python.exe"
        : ".venv/bin/python");
    const child = spawn(python, ["tests/citations/browser_server.py"], {
      cwd: service,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
      env: {
        ...process.env,
        PYTHONUTF8: "1",
        CITATION_TEST_API_PORT: String(apiPort),
        CITATION_TEST_WEB_PORT: uiPort,
        CITATION_TEST_DATA: directory + "data",
      },
    });
    child.stdout.on("data", (data) => {
      logs += data;
    });
    child.stderr.on("data", (data) => {
      logs += data;
    });
    for (let index = 0; index < 200; index++) {
      if (child.exitCode !== null) throw Error(logs);
      try {
        if ((await fetch(`http://127.0.0.1:${apiPort}/health`)).ok)
          return child;
      } catch {
        /* waiting for this owned API */
      }
      await delay(100);
    }
    throw Error("Citation fixture did not become ready. " + logs);
  }
  backend = await startBackend();
  const get = async (path) => {
    const response = await fetch(`http://127.0.0.1:${apiPort}` + path);
    assert.equal(response.status, 200);
    return response.json();
  };
  browser = await puppeteer.launch({ headless: true, protocolTimeout: 60000 });
  const page = await browser.newPage();
  page.setDefaultTimeout(30000);
  await page.setViewport({ width: 1600, height: 1050 });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(ui + "/search", { waitUntil: "domcontentloaded" });
  await page.waitForSelector('#upload-html[aria-disabled="false"]');
  assert.equal(
    await page.$(".search-page button"),
    null,
    "All legal-search buttons use WT UI"
  );
  const composer = await page.evaluate(() => {
    const upload = document.querySelector("#upload-html");
    const send = document.querySelector("#send");
    const box = upload.getBoundingClientRect();
    const sendBox = send.getBoundingClientRect();
    const label = upload.querySelector(".btn-text").getBoundingClientRect();
    return {
      display: getComputedStyle(upload).display,
      sameHeight: Math.abs(box.height - sendBox.height),
      sameRow: Math.abs(box.top - sendBox.top),
      centered: Math.abs(
        (box.top + box.bottom) / 2 - (label.top + label.bottom) / 2
      ),
    };
  });
  assert.match(
    composer.display,
    /^(inline-)?flex$/,
    "Upload retains WT button centering"
  );
  assert.ok(
    composer.sameHeight < 1 && composer.sameRow < 1 && composer.centered < 1,
    JSON.stringify(composer)
  );
  assert.equal(await page.$('.app-navigation a[href="/citations"]'), null);
  await page.type("#message", "请识别这份材料中的判例与法条引用。");
  const source = `<!doctype html><html><head><style>@import url('${trapUrl}/style');p{line-height:1.9}h1{color:#243d66}</style></head><body><h1>示例引用审核材料</h1><p>以下均为虚构的格式演示引用。</p><p>See <em>Example v. Sample</em>, 123 Test 456 (2026).</p><p>另参见《示例法》第十二条。</p><p>Article 14 of the Sample Act sets out a fictional rule.</p><img src="${trapUrl}/leak" onerror="top.__citationInjected=true"><script>top.__citationInjected=true</script></body></html>`;
  const upload = directory + "sample.html";
  writeFileSync(upload, source);
  const chooser = page.waitForFileChooser();
  await page.focus("#upload-html");
  await page.keyboard.press("Enter");
  await (await chooser).accept([upload]);
  await page.waitForSelector("[data-citation-document]");
  const id = await page.$eval(
    "[data-citation-document]",
    (element) => element.dataset.citationDocument
  );
  const chatId = new URL(page.url()).searchParams.get("conversation");
  assert.equal(new URL(page.url()).pathname, "/search");
  assert.ok(chatId);
  const endpoint = "/api/citations/documents/" + id;
  const chat = await get("/api/legal/conversations/" + chatId);
  assert.equal(chat.messages[0].kind, "citation_upload");
  assert.equal(chat.messages[0].content, "请识别这份材料中的判例与法条引用。");
  assert.equal(chat.messages[1].citationDocumentId, id);
  await page.waitForSelector(
    '.citation-chat-actions [data-download-citations][aria-disabled="false"]'
  );
  assert.equal(
    await page.$("[data-confirm-citations], .citation-review"),
    null
  );
  assert.equal(await page.$("input[type=search], input[type=checkbox]"), null);
  assert.ok(
    await page.$eval(
      ".citation-chat-workspace",
      (element) => element.getBoundingClientRect().height < 220
    )
  );
  assert.equal(
    await page.$eval("#upload-html", (element) => element.tagName),
    "WT-BUTTON"
  );
  assert.equal(
    await page.$$eval(
      ".citation-chat-actions wt-button",
      (elements) => elements.length
    ),
    2
  );
  assert.equal(
    await page.$eval(
      ".citation-chat-actions wt-button:first-child",
      (element) => getComputedStyle(element).backgroundColor
    ),
    "rgba(0, 0, 0, 0)",
    "WT plain buttons retain the library style"
  );
  assert.equal(
    await page.$eval(
      "#upload-html",
      (element) =>
        getComputedStyle(element.querySelector(".btn-text")).color ===
        getComputedStyle(element).color
    ),
    true,
    "Composer hint styles must not recolor WT button labels"
  );
  const value = await get(endpoint);
  assert.deepEqual(value.counts, { pending: 0, accepted: 3, rejected: 0 });
  const exported = await (
    await fetch(`http://127.0.0.1:${apiPort}${endpoint}/export`)
  ).text();
  for (const candidate of value.candidates)
    assert.ok(exported.includes(`data-citation-id="${candidate.id}"`));
  assert.ok(
    exported.includes("<em>") && exported.includes("《示例法》第十二条")
  );
  writeFileSync(directory + "exported.html", exported);
  const protocol = await page.createCDPSession();
  await protocol.send("Page.setDownloadBehavior", {
    behavior: "allow",
    downloadPath: directory,
  });
  await page.click(".citation-chat-actions [data-download-citations]");
  const downloadPath = directory + "sample-citations.html";
  for (let attempt = 0; attempt < 200 && !existsSync(downloadPath); attempt++)
    await delay(100);
  assert.equal(
    readFileSync(downloadPath, "utf8"),
    exported,
    "The WT download button downloads the generated result"
  );
  await page.screenshot({
    path: directory + "citations-desktop.png",
    fullPage: true,
    waitForFonts: false,
  });
  async function openPreview() {
    await page.focus(".citation-chat-actions wt-button:first-child");
    await page.keyboard.press("Space");
    await page.waitForSelector(".citation-file-drawer iframe");
    await page.waitForFunction(() => {
      const box = document
        .querySelector(".citation-file-drawer")
        .closest(".ant-drawer-content-wrapper")
        .getBoundingClientRect();
      return Math.abs(box.left - Math.max(0, innerWidth - 720)) < 1;
    });
  }
  async function closePreview() {
    await page.click('.citation-file-drawer [aria-label="关闭文件预览"]');
    await page.waitForSelector(".citation-file-drawer", { hidden: true });
  }
  await openPreview();
  const preview = await (await page.$("iframe")).contentFrame();
  await preview.click(`[data-citation-id="${value.candidates[0].id}"]`);
  await page.waitForFunction(
    (id) =>
      document
        .querySelector("iframe")
        ?.contentDocument?.querySelector("[data-citation-focus]")
        ?.getAttribute("data-citation-id") === id,
    {},
    value.candidates[0].id
  );
  await page.screenshot({
    path: directory + "citations-desktop-preview.png",
    fullPage: true,
    waitForFonts: false,
  });
  await closePreview();
  assert.equal(trapRequests, 0);
  assert.equal(
    await page.evaluate(() => Boolean(window.__citationInjected)),
    false
  );
  assert.equal((await get("/_test/citation-model")).calls, 1);
  await stopFixtureProcess(backend);
  backend = await startBackend();
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForFunction(() =>
    document
      .querySelector(".citation-chat-summary")
      ?.textContent.includes("已生成 3")
  );
  assert.deepEqual((await get(endpoint)).counts, value.counts);
  assert.equal((await get("/_test/citation-model")).calls, 0);
  await page.click("#new-chat");
  await page.waitForSelector(".welcome");
  assert.equal(await page.$("[data-citation-document]"), null);
  const historyLink = `[data-conversation="${chatId}"]`;
  assert.equal(await page.$eval(historyLink, element => element.tagName), 'A', 'Recent conversations are navigation links');
  assert.equal(await page.$eval(historyLink, element => getComputedStyle(element).boxShadow), 'none');
  await page.focus(historyLink);
  await page.keyboard.press('Enter');
  await page.waitForSelector(
    '[data-download-citations][aria-disabled="false"]'
  );
  assert.equal(await page.$eval(historyLink, element => element.getAttribute('aria-current')), 'page');
  await page.goto(ui + "/citations/" + id, { waitUntil: "domcontentloaded" });
  await page.waitForSelector(
    '[data-download-citations][aria-disabled="false"]'
  );
  assert.equal(new URL(page.url()).searchParams.get("conversation"), chatId);
  assert.equal(
    (await get("/api/legal/conversations/" + chatId)).messages.length,
    2
  );
  await page.setViewport({ width: 390, height: 844 });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth
    ),
    false
  );
  await page.screenshot({
    path: directory + "citations-mobile.png",
    fullPage: true,
    waitForFonts: false,
  });
  await openPreview();
  await page.screenshot({
    path: directory + "citations-mobile-preview.png",
    fullPage: true,
    waitForFonts: false,
  });
  await closePreview();
  assert.equal((await get("/_test/citation-model")).calls, 0);
  assert.equal(trapRequests, 0);
  assert.deepEqual(errors, []);
  console.log(
    "PASS: automatic in-chat HTML annotation, WT UI buttons with keyboard upload/preview and actual download, no confirmation, persisted restart, source formatting and mobile layout. No real model calls."
  );
  console.log("Artifacts: " + directory);
} catch (error) {
  console.error(logs);
  if (browser)
    for (const page of await browser.pages())
      console.error(
        (
          await page.evaluate(() => document.body.innerText).catch(() => "")
        ).slice(0, 3000)
      );
  throw error;
} finally {
  if (browser) {
    await Promise.race([browser.close().catch(() => {}), delay(5000)]);
    browser.process()?.kill();
  }
  if (backend) await stopFixtureProcess(backend);
  await vite.close();
  await new Promise((resolve) => trap.close(resolve));
}
