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
import { stopFixtureProcess } from "./fixtures/lunar-api-fixture.mjs";

const frontend = fileURLToPath(new URL("../..", import.meta.url));
const service = fileURLToPath(
  new URL("../../../services/lunar-api/", import.meta.url)
);
const python =
  service +
  (process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
const testSchema = "test_case_" + randomUUID().replaceAll("-", "").slice(0, 20);
const directory = fileURLToPath(
  new URL(`../../../.codex-temp/citations-e2e/${randomUUID()}/`, import.meta.url)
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
let sessionCookie = "";
try {
  await vite.listen();
  const ui = new URL(vite.resolvedUrls.local[0]).origin;
  const uiPort = new URL(ui).port;
  async function startBackend() {
    const child = spawn(python, ["-m", "tests.citations.browser_server"], {
      cwd: service,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
      env: {
        ...process.env,
        PYTHONUTF8: "1",
        CITATION_TEST_API_PORT: String(apiPort),
        CITATION_TEST_WEB_PORT: uiPort,
        CITATION_TEST_DATA: directory + "data",
        CITATION_TEST_SCHEMA: testSchema,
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
    const response = await fetch(`http://127.0.0.1:${apiPort}` + path, {
      headers: sessionCookie ? { Cookie: sessionCookie } : {},
    });
    assert.equal(response.status, 200);
    return response.json();
  };
  browser = await puppeteer.launch({ headless: true, protocolTimeout: 60000 });
  const page = await browser.newPage();
  page.setDefaultTimeout(30000);
  await page.setViewport({ width: 1600, height: 1050 });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(ui + "/search", { waitUntil: "domcontentloaded" });
  await page.waitForSelector("#auth-username");
  assert.match(page.url(), /\/login\?/);
  assert.equal(new URL(page.url()).searchParams.get("next"), "/search");
  assert.equal(await page.$("#message"), null, "Private chat must not mount before login");
  assert.equal((await fetch(`http://127.0.0.1:${apiPort}/api/legal/state`)).status, 401);
  await page.click("#auth-switch-mode");
  await page.waitForSelector("#auth-confirm-password");
  await page.screenshot({ path: directory + "registration.png", fullPage: true });
  await page.type("#auth-username", "citation-admin");
  await page.type("#auth-password", "Citation-test-password-2026");
  await page.type("#auth-confirm-password", "Citation-test-password-2026");
  await page.click("#auth-submit");
  const addAttachment = 'button[aria-label="添加附件"]';
  await page.waitForSelector(`${addAttachment}:enabled`);
  assert.equal(new URL(page.url()).pathname, "/search");
  sessionCookie = (await page.cookies()).filter(cookie => cookie.name === "lunar_session")
    .map(cookie => `${cookie.name}=${cookie.value}`).join("; ");
  assert.ok(sessionCookie, "Registration must create a server-side session cookie");
  assert.equal((await get("/api/auth/me")).user.role, "admin");
  assert.equal(await page.$("#upload-html"), null, "The upload option starts hidden");
  await page.waitForSelector(`${addAttachment} wt-icon svg`, { visible: true });
  const alignment = await page.$eval(addAttachment, (button) => {
    const buttonBox = button.getBoundingClientRect();
    const iconBox = button.querySelector("wt-icon svg").getBoundingClientRect();
    return {
      x: iconBox.left + iconBox.width / 2 - buttonBox.left - buttonBox.width / 2,
      y: iconBox.top + iconBox.height / 2 - buttonBox.top - buttonBox.height / 2,
    };
  });
  assert.ok(Math.abs(alignment.x) < 1 && Math.abs(alignment.y) < 1, `Upload icon offset: ${JSON.stringify(alignment)}`);
  assert.ok(await page.$("wt-button#send"));
  await page.click(addAttachment);
  await page.waitForSelector('#upload-html[role="menuitem"]', { visible: true });
  assert.equal(await page.$eval("#upload-html", (item) => item.textContent.trim()), "上传 HTML");
  await page.waitForSelector("#upload-html wt-icon svg", { visible: true });
  await page.waitForFunction(() => document.activeElement?.id === "upload-html");
  const menuIconOffset = await page.$eval("#upload-html", (item) => {
    const svg = item.querySelector("wt-icon svg");
    const { x, y, width, height } = svg.getBBox();
    const center = new DOMPoint(x + width / 2, y + height / 2).matrixTransform(svg.getScreenCTM());
    const label = item.querySelector("strong").getBoundingClientRect();
    return center.y - (label.top + label.height / 2);
  });
  assert.ok(Math.abs(menuIconOffset) < 1, `Upload menu icon offset: ${menuIconOffset}px`);
  await page.keyboard.press("Escape");
  await page.waitForSelector("#upload-html", { hidden: true });
  assert.ok(await page.$eval(addAttachment, (button) => button === document.activeElement));
  assert.equal(await page.$('.app-navigation a[href="/citations"]'), null);
  await page.type("#message", "请识别这份材料中的判例与法条引用。");
  const source = `<!doctype html><html><head><title>仅用于浏览器页签的标题</title><style>@import url('${trapUrl}/style');p{line-height:1.9}h1{color:#243d66}</style></head><body><h1>示例引用审核材料</h1><p style="background-image:url('${trapUrl}/background')">以下均为虚构的格式演示引用。</p><p>See <em>Example v. Sample</em>, 123 Test 456 (2026).</p><p>另参见《示例法》第十二条。</p><p>Article 14 of the Sample Act sets out a fictional rule.</p><p><del>原文删除线</del> <a href="${trapUrl}/link">外部链接示例</a></p><img src="${trapUrl}/leak" onerror="top.__citationInjected=true"><script>top.__citationInjected=true</script></body></html>`;
  const upload = directory + "sample.html";
  writeFileSync(upload, source);
  const chooser = page.waitForFileChooser();
  await page.focus(addAttachment);
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.activeElement?.id === "upload-html");
  await page.keyboard.press("Enter");
  await (await chooser).accept([upload]);
  await page.waitForSelector("#upload-html", { hidden: true });
  await page.waitForSelector("[data-citation-document]");
  assert.equal(await page.$eval("[data-citation-document]", (element) => element.getAttribute("aria-label")), "助手回复");
  assert.match(await page.$eval("[data-citation-document] .message-meta", (element) => element.textContent), /HTML 引用标注/);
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
  const value = await get(endpoint);
  assert.deepEqual(value.counts, { pending: 0, accepted: 3, rejected: 0 });
  const exported = await (
    await fetch(`http://127.0.0.1:${apiPort}${endpoint}/export`, { headers: { Cookie: sessionCookie } })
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
  const previewPanel = "#citation-file-panel";
  const previewEditor = previewPanel + ' .lunar-editor-host .ProseMirror[contenteditable="false"]';
  const previewClose = previewPanel + ' [aria-label="关闭文件预览"]';
  async function watchPreviewMotion() {
    await page.evaluate(() => {
      const workspace = document.querySelector(".search-page");
      const chat = workspace.querySelector("main");
      const stacked = matchMedia("(max-width: 1100px)").matches;
      const track = stacked ? "grid-template-rows" : "grid-template-columns";
      const size = () => chat.getBoundingClientRect()[stacked ? "height" : "width"];
      const motion = { sizes: [size()], finished: false };
      window.citationPreviewMotion = motion;
      const observer = new ResizeObserver(() => motion.sizes.push(size()));
      observer.observe(chat);
      function complete(event) {
        if (event.target !== workspace || event.propertyName !== track) return;
        observer.disconnect();
        workspace.removeEventListener("transitionend", complete);
        motion.sizes.push(size());
        motion.finished = true;
      }
      workspace.addEventListener("transitionend", complete);
    });
  }
  async function assertPreviewMotion(opening) {
    await page.waitForFunction(() => window.citationPreviewMotion.finished);
    const sizes = await page.evaluate(() => window.citationPreviewMotion.sizes);
    const [start] = sizes;
    const end = sizes.at(-1);
    const [min, max] = opening ? [end, start] : [start, end];
    assert.ok(max - min > 20, "Opening shrinks the chat and closing restores its size");
    assert.ok(sizes.some(size => size > min + 2 && size < max - 2), "The chat passes through intermediate sizes");
  }
  async function openPreview() {
    const before = await page.$eval(".search-page > main", chat => {
      const { width, height } = chat.getBoundingClientRect();
      return { width, height };
    });
    await watchPreviewMotion();
    await page.focus(".citation-chat-actions wt-button:first-child");
    await page.keyboard.press("Space");
    await page.waitForSelector(previewEditor);
    await page.waitForFunction((original) => {
      const chat = document.querySelector(".search-page > main").getBoundingClientRect();
      const panel = document.querySelector(".search-page > #citation-file-panel").getBoundingClientRect();
      if (innerWidth <= 1100) return panel.top >= chat.bottom - 1 && chat.height < original.height;
      return panel.left >= chat.right - 1 && chat.width < original.width;
    }, {}, before);
    await assertPreviewMotion(true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  }
  async function waitForPreviewClosed() {
    await assertPreviewMotion(false);
    await page.waitForSelector(previewPanel, { hidden: true });
    await page.waitForFunction(() => document.querySelector("#citation-file-panel").inert &&
      !document.querySelector("#citation-file-panel .lunar-editor-host"));
    assert.equal(
      await page.evaluate(() => document.activeElement.matches('.citation-chat-actions [aria-expanded="false"]')),
      true,
      "Close restores focus to the preview trigger",
    );
  }
  await openPreview();
  await page.waitForSelector(previewClose + " wt-icon-clear svg", { visible: true });
  assert.equal(await page.$(".search-page .chat-header, .search-page #refresh, .search-page .sidebar .brand"), null);
  assert.equal(await page.$(previewPanel + " [data-download-citations]"), null);
  assert.doesNotMatch(
    await page.$eval(previewEditor, element => element.textContent),
    /仅用于浏览器页签的标题/,
  );
  await page.hover(previewEditor + " del");
  await page.waitForSelector(previewEditor + " .review-change-actions", { hidden: true });
  assert.equal(
    await page.$eval(previewEditor + " em", element => element.innerText),
    "Example v. Sample",
  );
  assert.equal(
    await page.$(previewEditor + " a[href], " + previewEditor + " img[src^='http']"),
    null,
  );
  const citationMark = `${previewEditor} [data-citation-id="${value.candidates[0].id}"]`;
  const originalHighlight = await page.$eval(citationMark, mark => getComputedStyle(mark).backgroundColor);
  await page.click(citationMark);
  await page.waitForFunction(
    (selector, id) => {
      const marks = [...document.querySelectorAll(selector + " [data-citation-id]")]
        .filter(mark => mark.getAttribute("data-citation-id") === id);
      return marks.length > 0 && marks.every(mark => mark.hasAttribute("data-citation-focus"));
    },
    {},
    previewEditor,
    value.candidates[0].id
  );
  assert.notEqual(
    await page.$eval(citationMark, mark => getComputedStyle(mark).backgroundColor),
    originalHighlight,
    "Focused references have a visible highlight",
  );
  await page.screenshot({
    path: directory + "citations-desktop-preview.png",
    fullPage: true,
    waitForFonts: false,
  });
  await page.focus(previewClose);
  await watchPreviewMotion();
  await page.keyboard.press("Enter");
  await waitForPreviewClosed();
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
  await page.goto(ui + "/search?citation=" + encodeURIComponent(id), { waitUntil: "domcontentloaded" });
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
  await watchPreviewMotion();
  await page.click(previewClose);
  await waitForPreviewClosed();
  assert.equal((await get("/_test/citation-model")).calls, 0);
  await page.setViewport({ width: 1600, height: 1050 });
  await page.goto(ui + "/search?conversation=" + chatId, { waitUntil: "domcontentloaded" });
  await page.waitForSelector("#account-menu-button");

  async function signOut() {
    await page.locator("#account-menu-button").click();
    await page.locator("#auth-logout").click();
    await page.waitForSelector("#auth-username", { visible: true });
    assert.equal(await page.$("#message"), null);
  }

  async function signIn(username, register = false) {
    if (register) {
      await page.click("#auth-switch-mode");
      await page.waitForSelector("#auth-confirm-password");
    }
    for (const [selector, value] of [
      ["#auth-username", username],
      ["#auth-password", "Citation-test-password-2026"],
    ]) {
      await page.focus(selector);
      const modifier = process.platform === "darwin" ? "Meta" : "Control";
      await page.keyboard.down(modifier);
      await page.keyboard.press("KeyA");
      await page.keyboard.up(modifier);
      await page.keyboard.press("Backspace");
      await page.type(selector, value);
    }
    if (register) await page.type("#auth-confirm-password", "Citation-test-password-2026");
    await page.click("#auth-submit");
    await page.waitForSelector(`${addAttachment}:enabled`);
    sessionCookie = (await page.cookies()).filter(cookie => cookie.name === "lunar_session")
      .map(cookie => `${cookie.name}=${cookie.value}`).join("; ");
  }

  const originalSession = sessionCookie;
  await signOut();
  assert.equal((await fetch(`http://127.0.0.1:${apiPort}${endpoint}/export`, {
    headers: { Cookie: originalSession },
  })).status, 401, "Logout must revoke the server-side session");
  await signIn("citation-member", true);
  assert.equal((await get("/api/auth/me")).user.role, "member");
  const privateState = await get("/api/legal/state");
  assert.equal(JSON.stringify(privateState).includes(chatId), false);
  for (const path of [endpoint, endpoint + "/export", "/api/legal/conversations/" + chatId]) {
    assert.equal((await fetch(`http://127.0.0.1:${apiPort}` + path, {
      headers: { Cookie: sessionCookie },
    })).status, 404, "Other accounts must not access copied document or chat links");
  }
  await signOut();
  await signIn("citation-admin");
  assert.equal((await get("/api/legal/conversations/" + chatId)).messages.length, 2);
  await page.screenshot({ path: directory + "authenticated-workspace.png", fullPage: true });
  assert.equal(trapRequests, 0);
  assert.deepEqual(errors, []);
  console.log(
    "PASS: registration/login/logout, cross-user isolation, in-chat citations, downloads, persisted restart and mobile layout. No real model calls."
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
  await new Promise((resolve, reject) => {
    const cleanup = spawn(
      python,
      ["-m", "tests.database", "--cleanup-schema", testSchema],
      { cwd: service, windowsHide: true, stdio: ["ignore", "ignore", "pipe"] }
    );
    let errorOutput = "";
    cleanup.stderr.on("data", (data) => { errorOutput += data; });
    cleanup.once("error", reject);
    cleanup.once("exit", (code) => {
      if (code === 0) resolve();
      else reject(new Error("Citation test database cleanup failed: " + errorOutput));
    });
  });
}
