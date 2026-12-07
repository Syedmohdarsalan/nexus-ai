import { getSession, syncNavigation, mayWrite, signIn, appRequest, accessProblem } from "./session.js";

const byId = (id) => document.getElementById(id);
const fileInput = byId("csv-file");
const dropZone = byId("drop-zone");
const importButton = byId("import-valid");
const status = byId("intake-status");
const reviewLink = byId("review-invoices");
const previewUrl = "/api/v1/invoices/import/preview";
const importUrl = "/api/v1/invoices/import";
const pageSize = 8;
let selectedFile = null;
let preview = null;
let reading = null;
let importing = false;
let canImport = false;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function showError(message, retry = false) {
  byId("intake-error").textContent = message;
  byId("retry-preview").hidden = !retry;
  byId("error-box").hidden = !message;
}

async function upload(url, file, signal) {
  const body = new FormData();
  body.append("file", file, file.name);
  const response = await appRequest(url, { method: "POST", body, signal });
  if (response.ok) return response.json();
  const error = await response.json().catch(() => ({}));
  throw new Error(typeof error.detail === "string" ? error.detail : "The server could not process the file.");
}

function addCounts(entries) {
  const counts = byId("report-counts");
  counts.replaceChildren();
  for (const [label, value] of entries) {
    const group = element("div");
    group.append(element("dt", label), element("dd", value.toLocaleString()));
    counts.append(group);
  }
}

function identityCell(record) {
  const cell = element("td");
  cell.append(element("strong", record.vendor_name), element("span", record.invoice_number, "invoice-reference"));
  return cell;
}

function rowCells(record, kind) {
  if (kind === "rejected") {
    return [element("td", record.row), element("td", record.invoice_number || "—"), element("td", record.reason)];
  }
  if (kind === "valid") {
    const formatted = new Intl.NumberFormat("en", {
      style: "currency", currency: record.currency, currencyDisplay: "code",
    }).format(record.amount_minor / 100);
    return [identityCell(record), element("td", formatted), element("td", record.due_date)];
  }
  return [element("td", record.row), identityCell(record), element("td", record.id)];
}

function addTable(title, records, kind) {
  if (!records.length) return;
  const section = element("section", undefined, "report-block");
  section.id = kind + "-list";
  const heading = element("h3", title);
  heading.id = kind + "-title";
  const table = element("table");
  table.setAttribute("aria-labelledby", heading.id);
  const headers = {
    valid: [["Vendor / invoice"], ["Amount", "amount-col"], ["Due date", "date-col"]],
    rejected: [["Line", "row-no"], ["Invoice", "invoice-col"], ["Reason"]],
    saved: [["Line", "row-no"], ["Vendor / invoice"], ["Database ID", "id-col"]],
  };
  const headerRow = table.createTHead().insertRow();
  for (const [label, width] of headers[kind] || headers.saved) {
    const th = element("th", label, width);
    th.scope = "col";
    headerRow.append(th);
  }
  const body = table.createTBody();
  const pager = element("div", undefined, "pagination");
  const range = element("span");
  range.setAttribute("aria-live", "polite");
  const controls = element("div");
  const previous = element("button", "←");
  const next = element("button", "→");
  previous.type = next.type = "button";
  previous.setAttribute("aria-label", "Previous page of " + title.toLowerCase());
  next.setAttribute("aria-label", "Next page of " + title.toLowerCase());
  controls.append(previous, next);
  pager.append(range, controls);
  pager.hidden = records.length <= pageSize;
  let start = 0;
  function draw() {
    body.replaceChildren();
    for (const record of records.slice(start, start + pageSize)) {
      const cells = rowCells(record, kind);
      const labels = headers[kind] || headers.saved;
      for (const [index, cell] of cells.entries()) cell.dataset.label = labels[index][0];
      body.insertRow().append(...cells);
    }
    range.textContent = (start + 1) + "–" + Math.min(start + pageSize, records.length) + " of " + records.length;
    previous.disabled = start === 0;
    next.disabled = start + pageSize >= records.length;
  }
  previous.addEventListener("click", () => { start -= pageSize; draw(); if (previous.disabled) next.focus(); });
  next.addEventListener("click", () => { start += pageSize; draw(); if (next.disabled) previous.focus(); });
  draw();
  section.append(heading, table, pager);
  byId("report-tables").append(section);
}

function showReport(report, saved) {
  const total = report.total_invoices;
  const title = byId("report-title");
  title.textContent = saved ? "Import complete" : "Preview results";
  const captions = saved
    ? " rows processed. Existing invoices retain their original database IDs."
    : " rows checked. Review the results before saving to the local database.";
  byId("report-caption").textContent = total.toLocaleString() + captions;
  byId("report-tables").replaceChildren();
  if (saved) {
    addCounts([["Saved", report.imported_count], ["Already saved", report.skipped_count], ["Rejected", report.rejected_count]]);
    addTable("Saved invoices", report.imported_invoices, "saved");
    addTable("Already saved", report.skipped_invoices, "skipped");
    const first = report.imported_invoices[0] || report.skipped_invoices[0];
    if (first) reviewLink.href = "/review?" + new URLSearchParams({ priority: "all", invoice_id: first.id });
    reviewLink.hidden = !first;
  } else {
    addCounts([["Total rows", total], ["Valid invoices", report.valid_count], ["Rejected", report.rejected_count]]);
    addTable("Valid invoices", report.valid_invoices, "valid");
    reviewLink.hidden = true;
  }
  addTable("Rejected rows", report.rejected_invoices, "rejected");
  if (!total) {
    byId("report-tables").append(element("p", "The CSV has a header and no invoice rows.", "empty-report"));
  }
  importButton.hidden = saved || !report.valid_count;
  importButton.disabled = importButton.hidden;
  byId("report").hidden = false;
  byId("intake-layout").classList.add("has-report");
  byId("choose-file").textContent = "Choose another CSV";
  status.textContent = "";
  title.focus();
}

function beginSelection() {
  reading?.abort();
  reading = new AbortController();
  selectedFile = null;
  preview = null;
  importButton.disabled = true;
  importButton.hidden = true;
  byId("report").hidden = true;
  byId("intake-layout").classList.remove("has-report");
  byId("file-label").textContent = "Drop a CSV file here";
  byId("file-guidance").textContent = "UTF-8 CSV · Up to 1 MiB · 5,000 invoice rows";
  byId("choose-file").textContent = "Choose CSV";
  byId("report-tables").replaceChildren();
  fileInput.value = "";
  status.textContent = "";
  showError("");
  return reading;
}

async function loadSelection(file, sample = false) {
  if (importing || !canImport) return;
  const controller = beginSelection();
  try {
    if (sample) {
      status.textContent = "Loading the sample CSV…";
      const response = await fetch("/intake/sample.csv", { signal: controller.signal });
      if (!response.ok) throw new Error("The sample could not be loaded. Try again or choose your own CSV.");
      file = new File([await response.blob()], "fraud_test_invoices.csv", { type: "text/csv" });
    }
    if (controller.signal.aborted) return;
    if (!/\.csv$/i.test(file.name)) throw new Error("Choose a file with a .csv extension.");
    if (file.size > 1024 * 1024) throw new Error("This file exceeds 1 MiB. Split it into smaller CSV files.");
    selectedFile = file;
    byId("file-label").textContent = file.name;
    const kb = (file.size / 1024).toLocaleString(undefined, { maximumFractionDigits: 1 });
    byId("file-guidance").textContent = kb + " KiB · UTF-8 CSV";
    status.textContent = "Checking invoice rows…";
    const report = await upload(previewUrl, file, controller.signal);
    if (controller.signal.aborted) return;
    preview = report;
    showReport(report, false);
  } catch (error) {
    if (controller.signal.aborted) return;
    status.textContent = "";
    showError(error.message || "The preview could not be loaded.", Boolean(selectedFile));
  }
}

function chooseFiles(files) {
  if (importing || !files.length) return;
  if (files.length === 1) {
    loadSelection(files[0]);
  } else {
    beginSelection();
    showError("Choose one CSV file at a time.");
  }
}

function setImporting(value) {
  importing = value;
  for (const id of ["choose-file", "use-sample", "csv-file"]) byId(id).disabled = value;
  importButton.disabled = value || !canImport || !preview?.valid_count;
  byId("report").setAttribute("aria-busy", String(value));
}

importButton.addEventListener("click", async () => {
  if (importing || !canImport || !selectedFile || !preview?.valid_count) return;
  setImporting(true);
  showError("");
  status.textContent = "Saving valid invoices…";
  try {
    const report = await upload(importUrl, selectedFile);
    showReport(report, true);
    preview = null;
  } catch (error) {
    status.textContent = "";
    showError((error.message || "The import could not be confirmed.") + " Retry with the same file to match any invoices already saved.");
  } finally {
    setImporting(false);
  }
});

byId("choose-file").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => chooseFiles(fileInput.files));
byId("retry-preview").addEventListener("click", () => { if (selectedFile) loadSelection(selectedFile); });
byId("use-sample").addEventListener("click", () => loadSelection(null, true));

document.addEventListener("dragover", (event) => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  const over = dropZone.contains(event.target) && !importing;
  event.dataTransfer.dropEffect = over ? "copy" : "none";
  dropZone.classList.toggle("is-over", over);
});
dropZone.addEventListener("dragleave", (event) => {
  if (!dropZone.contains(event.relatedTarget)) dropZone.classList.remove("is-over");
});
document.addEventListener("drop", (event) => {
  if (!event.dataTransfer.types.includes("Files")) return;
  event.preventDefault();
  dropZone.classList.remove("is-over");
  if (dropZone.contains(event.target)) chooseFiles(event.dataTransfer.files);
});


async function start() {
  try {
    const session = await getSession();
    syncNavigation(session, "/intake");
    if (!session.authenticated) { signIn("/intake"); return; }
    if (session.user.role === "customer") { location.replace("/support"); return; }
    canImport = mayWrite(session.user);
    if (canImport) { byId("intake-layout").hidden = false; return; }
    const panel = byId("access-panel");
    panel.querySelector("h2").textContent = "Viewer access";
    panel.querySelector("p").textContent = "Your account can read invoices and review history. A reviewer or administrator can import CSV files.";
    const link = panel.querySelector("a");
    link.textContent = "Open review queue";
    link.href = "/review";
    panel.hidden = false;
  } catch { accessProblem("Reconnect to the local service to open invoice intake."); }
}
window.addEventListener("nexus-signout", () => {
  canImport = false;
  beginSelection();
  byId("intake-layout").hidden = true;
});
window.addEventListener("pagehide", () => reading?.abort());
start();
