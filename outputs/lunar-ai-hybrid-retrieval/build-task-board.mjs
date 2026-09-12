import fs from "node:fs/promises";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const outputDir = new URL("./", import.meta.url).pathname.replace(/^\/(.:\/)/, "$1");
const workbook = Workbook.create();
const overview = workbook.worksheets.add("Overview");
const tasks = workbook.worksheets.add("Task Board");
const risks = workbook.worksheets.add("Risks");
const decisions = workbook.worksheets.add("Decision Log");

const navy = "#17324D";
const teal = "#0F766E";
const pale = "#E8F1F5";
const line = "#CAD6DF";

overview.showGridLines = false;
overview.getRange("A1:F1").merge();
overview.getRange("A1").values = [["Lunar AI Hybrid Retrieval P6"]];
overview.getRange("A1:F1").format = {
  fill: navy,
  font: { bold: true, color: "#FFFFFF", size: 16 },
  rowHeight: 30,
};
overview.getRange("A3:B8").values = [
  ["Metric", "Value"],
  ["Total slices", 5],
  ["Done", 5],
  ["In Progress", 0],
  ["Progress", null],
  ["Active slice", "Complete / live external validation optional"],
];
overview.getRange("B7").formulas = [["=B5/B4"]];
overview.getRange("B7").format.numberFormat = "0%";
overview.getRange("A3:B3").format = { fill: teal, font: { bold: true, color: "#FFFFFF" } };
overview.getRange("A3:B8").format.borders = { preset: "outside", style: "thin", color: line };
overview.getRange("A:A").format.columnWidth = 22;
overview.getRange("B:B").format.columnWidth = 48;

const taskRows = [
  ["P6-001", "P6", "Contract", "Hybrid retrieval contract", "Define authority, HTTP schema, providers and failure codes", "Docs / Protocol", "Done", "High", "Codex", "P4/P5", "RFC and schemas fixed", "Protocol and HTTP contract verified", "Qdrant + MiniSearch + RRF", "2026-08-19"],
  ["P6-002", "P6", "Editor", "Complete retrieval catalog", "Generate block chunks and map hits back to exact candidates", "editor-tool", "Done", "High", "Codex", "P6-001", "Catalog covers targets beyond old prefix cap", "177 editor specs pass", "No prompt-budget truncation", "2026-08-19"],
  ["P6-003", "P6", "Service", "Hybrid retrieval service", "Embedding, Qdrant, MiniSearch and RRF endpoints", "ai-service", "Done", "High", "Codex", "P6-001", "Focused service tests pass", "56 service tests pass", "Fake store only in tests", "2026-08-19"],
  ["P6-004", "P6", "Frontend", "Two-stage orchestration", "Index, retrieve, rebuild exact context, then chat", "app-tool", "Done", "High", "Codex", "P6-002;P6-003", "Large-document no-selection flow works", "App TypeScript passes", "No prefix fallback", "2026-08-19"],
  ["P6-005", "P6", "Verification", "Regression and operations", "Tests, env docs, README and evidence", "All", "Done", "Medium", "Codex", "P6-002;P6-003;P6-004", "Focused and broad evidence recorded", "Typechecks and 233 tests pass", "Live external Qdrant not run", "2026-08-19"],
];
const taskHeaders = ["ID", "RFC", "Phase", "Capability Slice", "Task", "Layer", "Status", "Priority", "Owner", "Dependencies", "Exit Criteria", "Test Evidence", "Notes", "Last Updated"];
tasks.showGridLines = false;
tasks.getRange("A1:N1").values = [taskHeaders];
tasks.getRange("A2:N6").values = taskRows;
tasks.getRange("A1:N1").format = { fill: navy, font: { bold: true, color: "#FFFFFF" }, wrapText: true };
tasks.getRange("A1:N6").format.borders = { preset: "inside", style: "thin", color: line };
tasks.getRange("A1:N6").format.wrapText = true;
tasks.freezePanes.freezeRows(1);
tasks.getRange("A:A").format.columnWidth = 12;
tasks.getRange("B:C").format.columnWidth = 13;
tasks.getRange("D:D").format.columnWidth = 28;
tasks.getRange("E:E").format.columnWidth = 44;
tasks.getRange("F:J").format.columnWidth = 18;
tasks.getRange("K:M").format.columnWidth = 34;
tasks.getRange("N:N").format.columnWidth = 14;
tasks.getRange("G2:G100").dataValidation = { rule: { type: "list", values: ["Not Started", "In Progress", "Done", "Blocked", "Deferred"] } };

risks.showGridLines = false;
risks.getRange("A1:D1").values = [["Risk", "Mitigation", "Status", "Owner"]];
risks.getRange("A2:D6").values = [
  ["Gateway embedding model unavailable", "Independent embedding config; fail closed", "Active", "AI Service"],
  ["Revision indexing cost", "Version cache then incremental source-key updates", "Accepted", "Editor/Service"],
  ["Vector store becomes source authority", "Store opaque chunk IDs only; rebuild exact targets in editor", "Controlled", "Architecture"],
  ["Oversized block", "Split only at exact candidate boundaries", "Active", "Editor"],
  ["Ambiguous semantic target", "LLM selects existing candidate or returns message", "Controlled", "Provider"],
];
risks.getRange("A1:D1").format = { fill: navy, font: { bold: true, color: "#FFFFFF" } };
risks.getRange("A:D").format.columnWidth = 32;
risks.getRange("A1:D6").format.wrapText = true;

decisions.showGridLines = false;
decisions.getRange("A1:C1").values = [["Decision", "Rationale", "Date"]];
decisions.getRange("A2:C6").values = [
  ["Qdrant for dense vectors", "Independent from Core SQLite and purpose-built for filtered vector search", "2026-08-19"],
  ["MiniSearch for lexical retrieval", "Use proven BM25 implementation instead of custom token scoring", "2026-08-19"],
  ["RRF fusion", "Dense and BM25 scores are not directly comparable", "2026-08-19"],
  ["Block chunks for retrieval", "SourceText fragments are too small for semantic embeddings", "2026-08-19"],
  ["Exact targets rebuilt in browser", "Preserve SourceDocument as the only authority", "2026-08-19"],
];
decisions.getRange("A1:C1").format = { fill: navy, font: { bold: true, color: "#FFFFFF" } };
decisions.getRange("A:A").format.columnWidth = 34;
decisions.getRange("B:B").format.columnWidth = 64;
decisions.getRange("C:C").format.columnWidth = 14;
decisions.getRange("A1:C6").format.wrapText = true;

for (const sheet of [overview, tasks, risks, decisions]) {
  const used = sheet.getUsedRange();
  used.format.rowHeight = 22;
}
tasks.getRange("2:6").format.rowHeight = 40;
risks.getRange("2:6").format.rowHeight = 38;
decisions.getRange("2:6").format.rowHeight = 30;

await fs.mkdir(outputDir, { recursive: true });
for (const name of ["Overview", "Task Board", "Risks", "Decision Log"]) {
  const preview = await workbook.render({ sheetName: name, autoCrop: "all", scale: 1, format: "png" });
  await fs.writeFile(`${outputDir}${name.toLowerCase().replaceAll(" ", "-")}.png`, new Uint8Array(await preview.arrayBuffer()));
}
const inspection = await workbook.inspect({ kind: "table", range: "Overview!A1:B8", include: "values,formulas", tableMaxRows: 10, tableMaxCols: 4 });
await fs.writeFile(`${outputDir}inspection.ndjson`, inspection.ndjson, "utf8");
const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(`${outputDir}task-board.xlsx`);
