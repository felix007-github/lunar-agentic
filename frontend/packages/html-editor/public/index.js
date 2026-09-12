const fallbackHtml = `<!doctype html><html data-annotation-version="1.0"><head><meta charset="utf-8"><meta content="6JH0-7R53-S6NH-31P3-00000-00" name="docId"></head><body><div data-type="section" data-anno='{"guid":""}'><a id="explanatory" data-anno='{"anchorType":"local"}'></a><div><div><p><em>(This note is not part of the Instrument and does not purport to be a legal interpretation.)</em></p></div><div><p>These Rules regulate certain aspects of the practice and procedure of the District Court.</p></div></div></div></body></html>`;

const codeEditor = document.getElementById("codeEditor");
const richEditor = document.getElementById("richEditor");
const codeStatus = document.getElementById("codeStatus");
const richStatus = document.getElementById("richStatus");
const docIdValue = document.getElementById("docIdValue");
const annotationValue = document.getElementById("annotationValue");
const sectionValue = document.getElementById("sectionValue");
const sourceValue = document.getElementById("sourceValue");
let currentDocument = parseHtml(fallbackHtml);

codeEditor.language = "html";
codeEditor.content = fallbackHtml;
richEditor.content = currentDocument.html;
updateMetadata(currentDocument, "fallback");

initialize();

async function initialize() {
  await Promise.all([
    customElements.whenDefined("wt-code-editor"),
    customElements.whenDefined("wt-html-editor"),
  ]);
  await loadTestHtml();
}

function parseHtml(html) {
  const parser = new DOMParser();
  const document = parser.parseFromString(html, "text/html");
  const docId = document.querySelector('meta[name="docId"]')?.content || "-";
  const annotationVersion =
    document.documentElement.getAttribute("data-annotation-version") || "-";
  const sectionCount = document.body.querySelectorAll("[data-type]").length;

  return {
    html,
    document,
    bodyHtml: document.body.innerHTML,
    docId,
    annotationVersion,
    sectionCount,
  };
}

function updateMetadata(documentInfo, source) {
  docIdValue.textContent = documentInfo.docId;
  annotationValue.textContent = documentInfo.annotationVersion;
  sectionValue.textContent = String(documentInfo.sectionCount);
  sourceValue.textContent = source;
}

function setStatus(target, text) {
  target.textContent = text;
  window.clearTimeout(target.resetTimer);
  target.resetTimer = window.setTimeout(() => {
    target.textContent = target === codeStatus ? "HTML" : "ProseMirror preview";
  }, 1800);
}

async function loadTestHtml() {
  try {
    const response = await fetch("/test.html", { cache: "no-store" });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const html = await response.text();
    currentDocument = parseHtml(html);
    await codeEditor.setValue(html);
    richEditor.content = html;
    await richEditor.setEditorMode("rich");
    updateMetadata(currentDocument, "test.html");
    setStatus(codeStatus, "Loaded test.html");
    setStatus(richStatus, "Loaded test.html");
  } catch (error) {
    sourceValue.textContent = "fallback";
    setStatus(codeStatus, "test.html load failed");
    console.error(error);
  }
}

document.getElementById("loadTestHtml").addEventListener("click", loadTestHtml);

document.getElementById("formatCode").addEventListener("click", async () => {
  await codeEditor.formatDocument();
  setStatus(codeStatus, "Formatted");
});

document.getElementById("codeToRich").addEventListener("click", async () => {
  const html = await codeEditor.getValue(false);
  currentDocument = parseHtml(html);
  richEditor.content = html;
  await richEditor.setEditorMode("rich");
  updateMetadata(currentDocument, "code editor");
  setStatus(richStatus, "Updated from code");
});

document.getElementById("richToCode").addEventListener("click", async () => {
  const html = await richEditor.getHtml();
  currentDocument = parseHtml(html);
  await codeEditor.setValue(html);
  updateMetadata(currentDocument, "rich editor");
  setStatus(codeStatus, "Updated from rich");
});

document.getElementById("showRich").addEventListener("click", async () => {
  await richEditor.setEditorMode("rich");
  setStatus(richStatus, "Rich mode");
});

document.getElementById("showRaw").addEventListener("click", async () => {
  await richEditor.setEditorMode("raw");
  setStatus(richStatus, "Raw mode");
});
