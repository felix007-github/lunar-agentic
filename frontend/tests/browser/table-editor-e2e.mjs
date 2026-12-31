import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer";
import { createServer } from "vite";
import { componentAuthResponse, componentFixtureUser } from "./fixtures/auth.fixture.mjs";
import { mockedEditLease } from "./fixtures/edit-lease.fixture.mjs";

// Table editing is entirely local: this fixture needs neither Python nor an AI service.
const id = "table-editor-e2e";
const cellHitOnly = process.argv.includes("--cell-hit-only");
const hitDirectory = cellHitOnly ? fileURLToPath(new URL(`../../.cache/table-cell-hit/${randomUUID()}/`, import.meta.url)) : undefined;
if (hitDirectory) mkdirSync(hitDirectory, { recursive: true });
let saved =
  '<!doctype html><html><head><title>Table test</title></head><body><p id="before">Before table</p><table id="sample" data-keep="yes"><tbody><tr><td id="a">A</td><td id="b">B</td></tr><tr><td id="c">C</td><td id="d">D</td></tr></tbody></table><p id="after">After table</p></body></html>';
saved = saved.replace(
  '<table id="sample"',
  Array.from({ length: 7 }, (_, index) => `<p>Before table ${index + 1}</p>`).join("") + '<table id="sample"',
);
saved = saved.replace(
  "</body>",
  Array.from(
    { length: 35 },
    (_, index) => `<p>Document paragraph ${index + 1}</p>`,
  ).join("") + "</body>",
);
if (cellHitOnly) saved = '<!doctype html><html><body><p id="before">Before table</p><table id="sample"><tbody><tr><td id="wide"><p>Short</p></td><td id="nested"><p><strong>Bold <em>nested text</em></strong></p></td><td id="empty"><p></p></td></tr><tr><td id="rowspan" rowspan="2"><p>Rowspan</p></td><td id="colspan" colspan="2"><p>Colspan</p></td></tr><tr><td id="multi"><p>First paragraph</p><p><span>Second paragraph</span></p></td><td id="last">Last cell</td></tr></tbody></table><p id="after">After table</p></body></html>';
let saves = 0;
let htmlVersion = "0".repeat(32);
const vite = await createServer({
  cacheDir: fileURLToPath(
    new URL("../../node_modules/.vite-e2e/tables", import.meta.url),
  ),
  root: fileURLToPath(new URL("../..", import.meta.url)),
  optimizeDeps: { force: true },
  define: {
    "import.meta.env.VITE_API_URL": JSON.stringify("/api"),
    "import.meta.env.VITE_CORE_API_URL": JSON.stringify("/api"),
    "import.meta.env.VITE_AI_EDITOR_ENDPOINT": JSON.stringify(
      "/table-fixture/chat",
    ),
    "import.meta.env.VITE_AI_RETRIEVAL_ENDPOINT": JSON.stringify(
      "/table-fixture/retrieval",
    ),
  },
  server: { host: "127.0.0.1", port: 0, strictPort: false },
});
let browser;
let page;
try {
  await vite.listen();
  const origin = vite.resolvedUrls.local[0];
  browser = await puppeteer.launch({ headless: "shell", timeout: 120_000 });
  page = await browser.newPage();
  page.on("dialog", dialog => {
    if (dialog.type() === "beforeunload") void dialog.accept();
    else void dialog.dismiss();
  });
  await page.setViewport({ width: 1600, height: 1000 });
  page.setDefaultTimeout(30_000);
  page.setDefaultNavigationTimeout(120_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.setRequestInterception(true);
  const json = (body) => ({
    status: 200,
    contentType: "application/json",
    headers: {
      "access-control-allow-origin": "*",
      "access-control-allow-methods": "GET,PUT,OPTIONS",
      "access-control-allow-headers": "content-type",
    },
    body: JSON.stringify(body),
  });
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/table-fixture/"))
      return void request.respond(json({ items: [], has_more: false }));
    if (url.origin !== new URL(origin).origin || !url.pathname.startsWith("/api/")) return void request.continue();
    if (request.method() === "OPTIONS") return void request.respond(json({}));
    const account = componentAuthResponse(url.pathname, request.method());
    if (account) return void request.respond(json(account));
    const lease = mockedEditLease(request);
    if (lease?.id === id) return void lease.respond(htmlVersion, componentFixtureUser.displayName);
    if (url.pathname === `/api/html-documents/${id}`)
      return void request.respond(
        json({
          review_case_id: id,
          html_file_id: "table-html",
          html_version: htmlVersion,
          html: saved,
          html_filename: "table.html",
          created_at: "2026-11-18T00:00:00Z",
          update_at: "2026-11-18T00:00:00Z",
        }),
      );
    if (url.pathname === "/api/files/table-html/download")
      return void request.respond({
        status: 200,
        contentType: "text/html; charset=utf-8",
        headers: { "access-control-allow-origin": "*" },
        body: saved,
      });
    if (
      url.pathname === `/api/html-documents/${id}/html` &&
      request.method() === "PUT"
    ) {
      const payload = JSON.parse(request.postData());
      assert.equal(payload.expected_version, htmlVersion);
      saved = payload.html;
      htmlVersion = randomUUID().replaceAll("-", "");
      saves++;
      return void request.respond(json({ review_case_id: id, html_version: htmlVersion, html: saved }));
    }
    void request.respond({
      ...json({ error: "Unexpected fixture request" }),
      status: 500,
    });
  });
  const ready = () => page.waitForSelector('.ProseMirror[contenteditable="true"] #sample');
  async function reloadEditor() {
    await page.reload({ waitUntil: "domcontentloaded" });
    await ready();
    // These boundaries intentionally replace the fixture document. Recovery is
    // covered separately; discard its offer before measuring the table chrome.
    const discard = await page.evaluateHandle(() => [...document.querySelectorAll("wt-button")]
      .find(button => button.textContent.trim() === "放弃草稿"));
    if (discard.asElement()) {
      await discard.asElement().click();
      await page.waitForFunction(() => !document.body.textContent.includes("发现未保存的本机草稿"));
    }
    await discard.dispose();
  }
  const click = async (label) => {
    process.stdout.write(`Table UI: ${label}\n`);
    const selector = `[aria-label="${label}"]`;
    await page.locator(selector).click();
  };
  const chooseMenu = async (toolbarLabel, entryLabel) => {
    await click(toolbarLabel);
    const item = await page.waitForFunction(
      (label) => [...document.querySelectorAll(
        '.lunar-table-popover[role="menu"] [role^="menuitem"]:not(:disabled)',
      )].find(button => button.textContent.trim() === label),
      {},
      entryLabel,
    );
    try {
      await item.asElement().click();
    } finally {
      await item.dispose();
    }
  };
  const dragCells = async (first, last) => {
    const point = (selector) =>
      page.$eval(selector, (cell) => {
        const box = cell.getBoundingClientRect();
        return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
      });
    const from = await point(first),
      to = await point(last);
    await page.mouse.move(from.x, from.y);
    await page.mouse.down();
    await page.mouse.move(to.x, to.y, { steps: 15 });
    await page.mouse.up();
  };
  const dragPastTable = async () => {
    const point = (selector) =>
      page.$eval(selector, (element) => {
        const box = element.getBoundingClientRect();
        return { x: box.left + box.width / 2, y: box.top + box.height / 2 };
      });
    const start = await point(".ProseMirror #a"),
      end = await point(".ProseMirror #d"),
      outside = await point(".ProseMirror #after");
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    await page.mouse.move(end.x, end.y, { steps: 8 });
    await page.mouse.move(end.x, outside.y, { steps: 8 });
    await page.evaluate(
      () => new Promise((resolve) => requestAnimationFrame(resolve)),
    );
    const leaks = await page.evaluate(() => {
      const selection = getSelection();
      const node = selection?.focusNode;
      const element = node instanceof Element ? node : node?.parentElement;
      return {
        outside: !element?.closest(".ProseMirror #sample"),
        text: selection?.toString().includes("After table"),
      };
    });
    await page.mouse.up();
    assert.deepEqual(
      leaks,
      { outside: false, text: false },
      "Dragging beyond the table must keep the native selection inside the table.",
    );
    await page.keyboard.press("Escape");
  };
  const rowCount = () =>
    page.$eval(".ProseMirror #sample", (table) => table.rows.length);
  const save = async () => {
    const before = saves;
    await page.click('[title="Save HTML"]');
    await page.waitForFunction(() =>
      document.body.textContent.includes("HTML saved."),
    );
    assert.equal(saves, before + 1);
  };
  await page.goto(`${origin}human-loop/${id}`, {
    waitUntil: "domcontentloaded",
  });
  await ready();
  if (cellHitOnly) {
    await page.addStyleTag({ content: '.ProseMirror #sample{width:100%;table-layout:fixed}.ProseMirror #sample td{height:120px;padding:24px 34px;vertical-align:top}.ProseMirror #sample p{margin:0 0 16px}' });
    assert.equal(await page.$eval('.ProseMirror #rowspan', cell => cell.rowSpan), 2);
    assert.equal(await page.$eval('.ProseMirror #colspan', cell => cell.colSpan), 2);
    assert.equal((await page.$$('.ProseMirror #multi p')).length, 2);
    // Read the mounted controller only; pointer events drive every selection.
    await page.evaluate(() => {
      const host = document.querySelector('.lunar-editor-host');
      const fiberKey = Object.keys(host).find(key => key.startsWith('__reactFiber'));
      for (let fiber = host[fiberKey]; fiber; fiber = fiber.return) {
        for (let hook = fiber.memoizedState; hook; hook = hook.next) {
          const view = hook.memoizedState?.view;
          if (view?.dom === document.querySelector('.ProseMirror')) {
            window.__tableHitView = view;
            view.dom.addEventListener('mousedown', event => { window.__tableHitPointerCell = event.target.closest?.('td,th')?.id || null; }, true);
            return;
          }
        }
      }
      throw Error('Mounted editor controller was not found');
    });
    const probes = [], failures = [];
    async function probe(cellId, position) {
      await page.click('.ProseMirror #after');
      const point = await page.$eval(`.ProseMirror #${cellId}`, (cell, position) => {
        const box = cell.getBoundingClientRect();
        const x = position === 'left-padding' ? box.left + 10 : box.right - 20;
        const y = position === 'bottom-right' ? box.bottom - 20 : box.top + box.height / 2;
        const view = window.__tableHitView;
        const raw = view?.posAtCoords({ left: x, top: y });
        const resolved = raw && view.state.doc.resolve(raw.pos);
        let cellRange;
        view?.state.doc.descendants((node, pos) => {
          if ((['cell', 'header_cell'].includes(node.type.spec.tableRole) || ['table_cell', 'table_header'].includes(node.type.name)) && view.nodeDOM(pos) === cell) cellRange = { pos, nodeSize: node.nodeSize, contentFrom: pos + 1, contentTo: pos + node.nodeSize - 1 };
        });
        return { x, y, bounds: { left: box.left, top: box.top, right: box.right, bottom: box.bottom }, hitCell: document.elementFromPoint(x, y)?.closest('td,th')?.id, raw: raw && { ...raw, parentType: resolved.parent.type.name, cellRange } };
      }, position);
      assert.equal(point.hitCell, cellId, 'The real pointer must be inside the intended DOM cell');
      await page.mouse.click(point.x, point.y);
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      const selection = await page.evaluate(() => {
        const view = window.__tableHitView;
        if (!view) throw Error('The rendered editor must expose its actual ProseMirror view');
        const selected = view.state.selection;
        let modelCell = null;
        for (let depth = selected.$anchor.depth; depth > 0; depth--) {
          if (['cell', 'header_cell'].includes(selected.$anchor.node(depth).type.spec.tableRole) || ['table_cell', 'table_header'].includes(selected.$anchor.node(depth).type.name)) {
            const dom = view.nodeDOM(selected.$anchor.before(depth));
            modelCell = (dom instanceof Element ? dom : dom?.parentElement)?.closest('td,th')?.id || null;
            break;
          }
        }
        const native = getSelection(), node = native?.focusNode;
        return { pointerCell: window.__tableHitPointerCell, modelCell, nativeCell: (node instanceof Element ? node : node?.parentElement)?.closest('td,th')?.id || null, selection: selected.constructor.name, anchor: selected.anchor, head: selected.head, nativeOffset: native?.focusOffset };
      });
      assert.equal(selection.pointerCell, cellId, 'The actual mouse event must target the intended cell');
      const result = { cellId, position, point, ...selection }; probes.push(result);
      return result;
    }
    for (const viewportWidth of [1600, 1130]) {
      await page.setViewport({ width: viewportWidth, height: 1000 });
      for (const cellId of ['wide', 'nested', 'empty', 'rowspan', 'colspan', 'multi', 'last']) {
        for (const position of ['middle-right', 'bottom-right', 'left-padding']) {
          const result = await probe(cellId, position);
          if (result.modelCell !== cellId || result.nativeCell !== cellId) {
            failures.push({ viewportWidth, ...result });
            // Re-enter from outside the table so repeatability uses real clicks too.
            for (let repeat = 0; repeat < 2; repeat++) failures.push({ viewportWidth, repeat: repeat + 1, ...await probe(cellId, position) });
            writeFileSync(hitDirectory + 'probes.json', JSON.stringify({ probes, failures }, null, 2));
            await page.screenshot({ path: hitDirectory + 'failure.png', fullPage: true, waitForFonts: false });
            assert.equal(result.modelCell, cellId, `Blank-space click selected another model cell: ${JSON.stringify(result)}. Evidence: ${hitDirectory}`);
            assert.equal(result.nativeCell, cellId, `Blank-space click selected another native cell: ${JSON.stringify(result)}. Evidence: ${hitDirectory}`);
          }
        }
      }
    }
    writeFileSync(hitDirectory + 'probes.json', JSON.stringify({ probes, failures }, null, 2));
    assert.deepEqual(errors, []);
    console.log(`Table cell hit tests passed: ${probes.length} real clicks, DOM and ProseMirror cells agree. Evidence: ${hitDirectory}`);
  } else {
  await page.click(".ProseMirror #a p");
  await dragPastTable();
  await page.waitForSelector(".lunar-table-toolbar");
  await page.waitForFunction(() => {
    const bar = document
      .querySelector(".lunar-table-toolbar")
      .getBoundingClientRect();
    const table = document
      .querySelector(".ProseMirror #sample")
      .getBoundingClientRect();
    const editor = document
      .querySelector(".ProseMirror")
      .getBoundingClientRect();
    return (
      bar.bottom < table.top &&
      bar.left >= editor.left &&
      bar.right <= editor.right
    );
  });
  assert.equal(
    await page.$eval(
      ".lunar-table-toolbar",
      (bar) => getComputedStyle(bar).position,
    ),
    "fixed",
  );
  assert.equal(
    await page.$$eval(
      ".lunar-table-toolbar__tool",
      (buttons) => buttons.length,
    ),
    6,
  );
  assert.equal(
    await page.$$eval(
      ".lunar-table-selection__cell",
      (cells) => cells.length,
    ),
    1,
  );
  await page.waitForFunction(() =>
    [
      ...document.querySelectorAll(
        ".lunar-table-toolbar__icon > wt-icon:first-child",
      ),
    ].every((icon) => icon.querySelector("svg")),
  );
  assert.equal(
    await page.$eval('button[aria-label="Columns"]', button => button.title),
    "Columns",
  );
  await page.keyboard.down("Alt");
  await page.keyboard.press("F10");
  await page.keyboard.up("Alt");
  assert.equal(
    await page.evaluate(() =>
      document.activeElement.getAttribute("aria-label"),
    ),
    "Columns",
  );
  await page.keyboard.press("ArrowRight");
  assert.equal(
    await page.evaluate(() =>
      document.activeElement.getAttribute("aria-label"),
    ),
    "Rows",
  );
  await page.keyboard.press("Escape");
  assert.equal(
    await page.evaluate(() =>
      document.activeElement.classList.contains("ProseMirror"),
    ),
    true,
  );
  await page.evaluate(() => {
    for (
      let element = document.querySelector(
        ".ProseMirror #sample",
      ).parentElement;
      element;
      element = element.parentElement
    ) {
      if (
        element.scrollHeight > element.clientHeight + 100 &&
        /auto|scroll/.test(getComputedStyle(element).overflowY)
      ) {
        window.tableTestScroller = element;
        return;
      }
    }
    throw new Error("Scrollable editor viewport not found");
  });
  await click("Columns");
  const columnsMenu = '.lunar-table-popover[role="menu"][aria-label="Columns"]';
  await page.waitForSelector(columnsMenu, { visible: true });
  const columnPositions = menuSelector => {
    const button = document.querySelector('button[aria-label="Columns"]')?.getBoundingClientRect();
    const menu = document.querySelector(menuSelector)?.getBoundingClientRect();
    if (!button || !menu) return null;
    return { top: button.top, gap: menu.top - button.bottom, offset: menu.left - button.left };
  };
  for (const delta of [64, -36]) {
    const before = await page.evaluate(columnPositions, columnsMenu);
    assert.ok(before, "Column menu must stay open during scrolling");
    await page.evaluate(amount => { window.tableTestScroller.scrollTop += amount; }, delta);
    await page.waitForFunction(
      (menuSelector, previous) => {
        const button = document.querySelector('button[aria-label="Columns"]')?.getBoundingClientRect();
        const menu = document.querySelector(menuSelector)?.getBoundingClientRect();
        return button && menu && Math.abs(button.top - previous.top) > 15
          && Math.abs(menu.top - button.bottom - previous.gap) < 2
          && Math.abs(menu.left - button.left - previous.offset) < 2;
      },
      { timeout: 5000 },
      columnsMenu,
      before,
    );
  }
  await page.evaluate(() => {
    window.tableTestScroller.scrollTop = window.tableTestScroller.scrollHeight;
  });
  await page.waitForSelector(".lunar-table-toolbar", { hidden: true });
  await page.waitForSelector(columnsMenu, { hidden: true });
  await page.evaluate(() => {
    window.tableTestScroller.scrollTop = 0;
  });
  await page.waitForSelector(".lunar-table-toolbar", { visible: true });
  await page.setViewport({ width: 1000, height: 800 });
  // The narrow layout stacks chat below the editor. The selected cell now
  // sits below the shorter viewport, where the toolbar must stay hidden.
  await page.waitForSelector(".lunar-table-toolbar", { hidden: true });
  await page.$eval(".ProseMirror #a", cell => cell.scrollIntoView({ block: "center" }));
  await page.waitForFunction(() => {
    const box = document
      .querySelector(".lunar-table-toolbar")
      ?.getBoundingClientRect();
    const viewport = document.querySelector(".document-page__editor").getBoundingClientRect();
    return box && box.left >= viewport.left && box.right <= viewport.right
      && box.top >= 90 && box.bottom <= viewport.bottom;
  });
  await page.setViewport({ width: 1600, height: 1000 });
  await page.click(".ProseMirror #a p");
  await page.click(".document-page__content-title strong");
  await page.waitForSelector(".lunar-table-toolbar", { hidden: true });
  await page.click(".ProseMirror #a p");
  await page.waitForSelector(".lunar-table-toolbar", { visible: true });
  await click("Table caption");
  await page.waitForSelector(".ProseMirror #sample caption");
  assert.equal(
    await page.$eval('[aria-label="Table caption"]', (button) =>
      button.getAttribute("aria-pressed"),
    ),
    "true",
  );
  await click("Table caption");
  await page.waitForSelector(".ProseMirror #sample caption", { hidden: true });
  await click("Merge and split cells");
  await page.waitForSelector(".lunar-table-cell-menu__hint", {
    visible: true,
  });
  assert.match(
    await page.$eval(
      ".lunar-table-cell-menu__hint",
      (element) => element.textContent,
    ),
    /Drag across cells/,
  );
  const cellMenu = '.lunar-table-popover[role="menu"][aria-label="Merge and split cells"]';
  assert.equal(
    await page.$eval(cellMenu, (element) =>
      [...element.querySelectorAll('[role="menuitem"]')]
        .find((item) => item.textContent === "Merge cells")
        .disabled,
    ),
    true,
  );
  await click("Merge and split cells");
  await page.waitForSelector(cellMenu, { hidden: true });
  await page.click(".ProseMirror #a p");
  if (process.env.TABLE_EDITOR_SCREENSHOT)
    await page.screenshot({
      path: process.env.TABLE_EDITOR_SCREENSHOT.replace(
        ".png",
        "-single-cell.png",
      ),
    });
  await dragCells(".ProseMirror #a", ".ProseMirror #d");
  assert.match(
    await page.$eval(".lunar-table-toolbar__help", (el) => el.textContent),
    /4 cells selected/,
  );
  await page.waitForFunction(
    () => document.querySelectorAll(".lunar-table-cell--selected").length === 4,
  );
  if (process.env.TABLE_EDITOR_SCREENSHOT)
    await page.screenshot({
      path: process.env.TABLE_EDITOR_SCREENSHOT.replace(
        ".png",
        "-multiple-cells.png",
      ),
    });
  await chooseMenu("Merge and split cells", "Merge cells");
  await page.waitForFunction(
    () =>
      document
        .querySelector(".ProseMirror #sample td")
        ?.getAttribute("colspan") === "2",
  );
  assert.equal(
    await page.$eval(".ProseMirror #sample td", (cell) => cell.rowSpan),
    2,
  );
  await page.evaluate(
    () =>
      new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)),
      ),
  );
  const mergeCaret = await page.evaluate(() => {
    const selection = getSelection(),
      node = selection?.focusNode,
      element = node instanceof Element ? node : node?.parentElement;
    return {
      cell: element?.closest("td, th")?.id,
      collapsed: selection?.isCollapsed,
      focused: document.activeElement?.classList.contains("ProseMirror"),
    };
  });
  assert.deepEqual(
    mergeCaret,
    { cell: "a", collapsed: true, focused: true },
    "Merging should leave the caret in the merged cell after the menu closes.",
  );
  await page.keyboard.type("Caret probe");
  assert.equal(
    await page.$eval(".ProseMirror #a", (cell) => cell.textContent),
    "Caret probeABCD",
  );
  assert.equal(
    await page.$eval(
      ".ProseMirror #after",
      (paragraph) => paragraph.textContent,
    ),
    "After table",
  );
  await click("Undo");
  await page.waitForFunction(
    () => document.querySelector(".ProseMirror #a").textContent === "ABCD",
  );
  await click("Undo");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror #sample td").length === 4,
  );
  await click("Redo");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror #sample td").length === 1,
  );
  await chooseMenu("Merge and split cells", "Split cell");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror #sample td").length === 4,
  );
  await chooseMenu("Rows", "Insert row below");
  assert.equal(await rowCount(), 3);
  await chooseMenu("Columns", "Insert column left");
  await page.waitForFunction(
    () =>
      document.querySelector(".ProseMirror #sample").rows[0].cells.length === 3,
  );
  await chooseMenu("Rows", "Set heading row");
  await page.waitForFunction(
    () =>
      document.querySelectorAll('.ProseMirror #sample th[scope="col"]')
        .length === 3,
  );
  await click("Cell properties");
  await page.waitForSelector(".lunar-table-properties");
  await click("Cell background #fff0b3");
  await click("Table properties");
  await page.waitForSelector('.lunar-table-properties [aria-label="50%"]');
  await page.waitForFunction(
    () =>
      document.querySelectorAll(
        '.lunar-table-popover[role="dialog"]',
      ).length === 1,
  );
  await click("50%");
  await page.waitForFunction(
    () => document.querySelector(".ProseMirror #sample").style.width === "50%",
  );
  await page.click(".ProseMirror #after");
  await save();
  assert.match(saved, /data-keep="yes"/);
  assert.match(saved, /width: 50%/);
  assert.match(saved, /background-color: rgb\(255, 240, 179\)/);
  assert.match(saved, /<p id="after">After table<\/p>/);
  assert.doesNotMatch(
    saved,
    /lunar-table-cell--selected|lunar-table-resize-controls|lunar-table-selection|lunar-table-toolbar/,
  );
  await reloadEditor();
  assert.equal(await rowCount(), 3);
  assert.equal(
    await page.$eval(".ProseMirror #sample", (table) => table.style.width),
    "50%",
  );
  await page.click(".ProseMirror #after");
  await page.keyboard.press("End");
  await click("Insert table");
  await page.waitForSelector(".lunar-table-picker");
  await click("Insert 2 rows and 3 columns");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror table").length === 2,
  );
  assert.equal(
    await page.$$eval(
      ".ProseMirror table",
      (tables) => tables.at(-1).rows.length,
    ),
    2,
  );
  await page.waitForSelector('[aria-label="Table tools"]');
  await click("Table properties");
  await page.waitForSelector('.lunar-table-properties [aria-label="Delete table"]');
  await click("Delete table");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror table").length === 1,
  );
  await click("Undo");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror table").length === 2,
  );
  if (process.env.TABLE_EDITOR_SCREENSHOT)
    await page.screenshot({
      path: process.env.TABLE_EDITOR_SCREENSHOT,
      fullPage: true,
    });
  // Empty cells can be drag-selected, merged, saved, reloaded and split again.
  saved =
    '<table id="sample"><tbody><tr><td><p></p></td><td><p></p></td></tr><tr><td><p></p></td><td><p></p></td></tr></tbody></table>';
  await reloadEditor();
  const firstEmpty = ".ProseMirror #sample tr:first-child td:first-child";
  const lastEmpty = ".ProseMirror #sample tr:nth-child(2) td:nth-child(2)";
  await dragCells(firstEmpty, lastEmpty);
  await page.waitForFunction(
    () => document.querySelectorAll(".lunar-table-cell--selected").length === 4,
  );
  await chooseMenu("Merge and split cells", "Merge cells");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror #sample td").length === 1,
  );
  assert.equal(
    await page.$eval(".ProseMirror #sample td", (cell) => cell.colSpan),
    2,
  );
  await save();
  assert.match(saved, /colspan="2"/);
  assert.match(saved, /rowspan="2"/);
  await reloadEditor();
  await page.click(".ProseMirror #sample td p", { offset: { x: 2, y: 12 } });
  await chooseMenu("Merge and split cells", "Split cell");
  await page.waitForFunction(
    () => document.querySelectorAll(".ProseMirror #sample td").length === 4,
  );
  await dragCells(lastEmpty, firstEmpty);
  await page.waitForFunction(
    () => document.querySelectorAll(".lunar-table-cell--selected").length === 4,
  );
  await page.keyboard.press("Escape");
  await page.waitForFunction(
    () => document.querySelectorAll(".lunar-table-cell--selected").length === 0,
  );
  await page.keyboard.down("Shift");
  await page.click(lastEmpty);
  await page.keyboard.up("Shift");
  await page.waitForFunction(
    () => document.querySelectorAll(".lunar-table-cell--selected").length === 4,
  );
  await page.keyboard.press("Escape");

  // A tall, wide table keeps its toolbar inside the editor while either axis scrolls.
  saved =
    '<p>Long table</p><table id="sample" style="width: 2000px"><tbody>' +
    Array.from(
      { length: 40 },
      (_, row) =>
        "<tr>" +
        Array.from(
          { length: 8 },
          (_, col) =>
            `<td id="long-${row}-${col}"><p>Row ${row + 1}, cell ${
              col + 1
            }</p></td>`,
        ).join("") +
        "</tr>",
    ).join("") +
    "</tbody></table>";
  await reloadEditor();
  await page.click(".ProseMirror #long-30-0 p");
  await page.waitForFunction(() => {
    const bar = document.querySelector(".lunar-table-toolbar");
    const root = document.querySelector(".ProseMirror").getBoundingClientRect();
    const box = bar?.getBoundingClientRect();
    return (
      bar?.dataset.placement === "inside" &&
      box.top >= root.top &&
      box.top < root.top + 50
    );
  });
  const textRange = await page.$eval(
    ".ProseMirror #long-30-0 p",
    (paragraph) => {
      const range = document.createRange();
      range.setStart(paragraph.firstChild, 0);
      range.setEnd(paragraph.firstChild, 3);
      const box = range.getBoundingClientRect();
      return {
        left: box.left + 1,
        right: box.right - 1,
        y: box.top + box.height / 2,
      };
    },
  );
  await page.mouse.move(textRange.left, textRange.y);
  await page.mouse.down();
  await page.mouse.move(textRange.right, textRange.y, { steps: 6 });
  await page.mouse.up();
  assert.equal(
    await page.evaluate(() => getSelection().toString().trim()),
    "Row",
  );
  assert.equal(
    await page.$$eval(".lunar-table-cell--selected", (cells) => cells.length),
    0,
  );
  await page.mouse.click((textRange.left + textRange.right) / 2, textRange.y, {
    clickCount: 2,
  });
  assert.equal(
    await page.evaluate(() => getSelection().toString().trim()),
    "Row",
  );
  await page.mouse.click((textRange.left + textRange.right) / 2, textRange.y, {
    clickCount: 3,
  });
  assert.equal(
    await page.evaluate(() => getSelection().toString().trim()),
    "Row 31, cell 1",
  );
  const videoDrag = await page.$eval(".ProseMirror #sample", (table) => {
    const point = (r, c) => {
      const box = table.rows[r].cells[c].getBoundingClientRect();
      return { x: box.left + 16, y: box.top + box.height / 2 };
    };
    let scroller = table;
    while (
      scroller &&
      !(
        scroller.scrollHeight > scroller.clientHeight + 50 &&
        /auto|scroll/.test(getComputedStyle(scroller).overflowY)
      )
    )
      scroller = scroller.parentElement;
    window.videoTestScroller = scroller;
    return {
      start: point(30, 0),
      end: point(32, 2),
      boundary: {
        x: table.rows[32].cells[3].getBoundingClientRect().left,
        y: point(32, 2).y,
      },
      scrollTop: scroller?.scrollTop,
    };
  });
  await page.mouse.move(videoDrag.start.x, videoDrag.start.y);
  await page.mouse.down();
  for (let i = 0; i < 3; i++) {
    await page.mouse.move(videoDrag.end.x, videoDrag.end.y, { steps: 10 });
    await page.mouse.move(videoDrag.boundary.x, videoDrag.boundary.y, {
      steps: 4,
    });
    await page.mouse.move(videoDrag.end.x, videoDrag.end.y, { steps: 4 });
    const state = await page.evaluate(() => ({
      cells: document.querySelectorAll(".lunar-table-cell--selected").length,
      scrollTop: window.videoTestScroller?.scrollTop,
      nativeHighlight: getComputedStyle(
        document.querySelector(".ProseMirror #long-35-7 p"),
        "::selection",
      ).backgroundColor,
      handles: [
        ...document.querySelectorAll(".lunar-table-column-handle"),
      ].every((handle) => getComputedStyle(handle).pointerEvents === "none"),
    }));
    assert.equal(state.cells, 9);
    assert.ok(Math.abs(state.scrollTop - videoDrag.scrollTop) <= 2);
    assert.equal(state.nativeHighlight, "rgba(0, 0, 0, 0)");
    assert.equal(state.handles, true);
  }
  await page.mouse.up();
  await page.keyboard.press("Escape");
  await page.evaluate(() => {
    document.querySelector(".lunar-table-scroll").scrollLeft = 400;
  });
  await page.waitForFunction(() => {
    const table = document
      .querySelector(".ProseMirror #sample")
      .getBoundingClientRect();
    const frame = document
      .querySelector(".lunar-table-selection")
      .getBoundingClientRect();
    const bar = document
      .querySelector(".lunar-table-toolbar")
      .getBoundingClientRect();
    const root = document.querySelector(".ProseMirror").getBoundingClientRect();
    return (
      table.left < root.left &&
      frame.left >= root.left - 2 &&
      frame.right <= root.right + 2 &&
      bar.left >= root.left &&
      bar.right <= root.right
    );
  });
  assert.deepEqual(errors, []);
  process.stdout.write(
    "Table editor browser E2E passed: floating icon toolbar, tooltip/keyboard focus, scroll/resize clipping, captions, merge/split, row/column commands, properties, save/reload and undo/redo.\n",
  );
  }
} catch (error) {
  if (process.env.TABLE_EDITOR_SCREENSHOT)
    await page?.screenshot({
      path: process.env.TABLE_EDITOR_SCREENSHOT.replace(".png", "-failed.png"),
      fullPage: true,
    });
  throw error;
} finally {
  await browser?.close();
  await vite.close();
}
