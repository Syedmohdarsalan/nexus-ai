"use strict";

const byId = (id) => document.getElementById(id);
const priorities = { high: "High", review: "Review", routine: "Routine" };
const priorityNames = { high: "high-priority", review: "review-priority", routine: "routine", flagged: "flagged" };
const pageSize = 8;
const selection = { live: null, demo: null };
let source = "live";
let offset = 0;
let page = null;
let activeRequest = null;

function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function money(minor, currency) {
  // A median between two invoice amounts can contain half a minor unit.
  const amount = Number(minor);
  return new Intl.NumberFormat(currency === "INR" ? "en-IN" : "en-US", {
    style: "currency", currency, minimumFractionDigits: 2,
    maximumFractionDigits: Number.isInteger(amount) ? 2 : 3,
  }).format(amount / 100);
}

function priorityBadge(priority) {
  return element("span", "badge badge-" + priority, priorities[priority]);
}

function definition(list, label, value) {
  const part = element("div");
  part.append(element("dt", "", label), element("dd", "", value));
  list.append(part);
}

function flagCard(flag, currency) {
  const card = element("article", "flag");
  card.append(element("h4", "", flag.title), element("p", "", flag.explanation));
  const evidence = element("details");
  const fields = element("dl", "evidence");
  const labels = {
    observed_minor: "Invoice amount", threshold_minor: "Rule threshold", median_minor: "Vendor median",
    multiplier: "Median multiplier", history_count: "Earlier invoices",
  };
  for (const [key, value] of Object.entries(flag.evidence)) {
    let displayed = String(value);
    if (key.endsWith("_minor")) displayed = money(value, currency);
    if (key === "multiplier") displayed += "×";
    definition(fields, labels[key] || key.replaceAll("_", " "), displayed);
  }
  evidence.append(element("summary", "", "Rule evidence"), fields);
  card.append(evidence);
  return card;
}

function renderDetail(invoice) {
  const detail = byId("detail");
  const facts = element("dl", "facts");
  const due = new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
  }).format(new Date(invoice.due_date + "T00:00:00Z"));
  definition(facts, "Invoice amount", money(invoice.amount_minor, invoice.currency) + " " + invoice.currency);
  definition(facts, "Due date", due);
  definition(facts, "Earlier vendor invoices", invoice.history_count + " in " + invoice.currency);
  definition(facts, "Demo policy version", invoice.policy_version);
  const badge = priorityBadge(invoice.priority);
  badge.classList.add("detail-badge");
  detail.replaceChildren(
    element("p", "detail-id", invoice.invoice_number), element("h3", "detail-vendor", invoice.vendor_name),
    badge, facts, element("h3", "flags-title", "Risk flags (" + invoice.flags.length + ")"),
  );
  if (invoice.flags.length) {
    detail.append(...invoice.flags.map((flag) => flagCard(flag, invoice.currency)));
  } else {
    detail.append(element("p", "routine-copy", "No review rules were triggered for this invoice."));
  }
  if (invoice.history_count < invoice.history_required) {
    detail.append(element("p", "routine-copy", "The vendor comparison needs at least " + invoice.history_required
      + " earlier invoices in " + invoice.currency + ". This invoice has " + invoice.history_count + "."));
  }
}

function selectInvoice(invoice, moveToDetail) {
  selection[source] = invoice.invoice_id;
  for (const row of byId("invoices").querySelectorAll("button")) {
    if (row.dataset.id === String(invoice.invoice_id)) row.setAttribute("aria-current", "true");
    else row.removeAttribute("aria-current");
  }
  renderDetail(invoice);
  if (moveToDetail && window.matchMedia("(max-width: 760px)").matches) byId("detail-title").focus();
  if (moveToDetail) byId("status").textContent = "Showing details for " + invoice.invoice_number + ".";
}

function invoiceRow(invoice) {
  const entry = element("li");
  const button = element("button", "row list-grid");
  button.type = "button";
  button.dataset.id = invoice.invoice_id;
  button.setAttribute("aria-controls", "detail");
  const identity = element("span", "identity");
  const words = invoice.vendor_name.trim().split(/\s+/u);
  const initials = Array.from(words[0]).slice(0, words.length > 1 ? 1 : 2).join("")
    + (words.length > 1 ? Array.from(words.at(-1))[0] : "");
  const avatar = element("span", "avatar", initials.toUpperCase());
  avatar.setAttribute("aria-hidden", "true");
  avatar.dataset.tone = invoice.vendor_name.codePointAt(0) % 4;
  const vendor = element("span", "vendor-text");
  vendor.append(element("span", "vendor", invoice.vendor_name), element("span", "invoice-no", invoice.invoice_number));
  identity.append(avatar, vendor);
  const chevron = element("span", "chev", "›");
  chevron.setAttribute("aria-hidden", "true");
  button.append(identity, element("span", "amount", money(invoice.amount_minor, invoice.currency)), priorityBadge(invoice.priority), chevron);
  button.addEventListener("click", () => selectInvoice(invoice, true));
  entry.append(button);
  return entry;
}

function setCounts(counts) {
  for (const key of Object.keys(priorities)) {
    byId("count-" + key).textContent = counts ? counts[key].toLocaleString("en-US") : "—";
  }
}

function queueMessage(title, description, actionLabel, action) {
  const block = byId("queue-state");
  block.replaceChildren(element("strong", "", title));
  if (description) block.append(element("p", "", description));
  if (action) {
    const button = element("button", "state-action", actionLabel);
    button.type = "button";
    button.addEventListener("click", action);
    block.append(button);
  }
  block.hidden = false;
}

function showEmptyPage(data) {
  const priority = byId("priority").value;
  const hasOtherPriorities = Object.values(data.counts).some((count) => count > 0);
  const currency = byId("currency").value;
  if (hasOtherPriorities && priority !== "all") {
    queueMessage("No " + priorityNames[priority] + " invoices", "Other invoices are available for this currency selection.", "Show all priorities", () => {
      byId("priority").value = "all";
      changeFilters();
    });
  } else if (currency) {
    queueMessage("No matching invoices", "The current source has no invoices for this filter combination.", "Clear filters", () => {
      byId("currency").value = "";
      byId("priority").value = "all";
      changeFilters();
    });
  } else if (source === "live") {
    queueMessage("Your local queue is empty", "Create or import invoices using the API, or explore the read-only demo.", "View demo invoices", () => changeSource("demo"));
  } else {
    queueMessage("No matching demo invoices", "Choose another priority to see more of the sample dataset.");
  }
  byId("detail").replaceChildren(element("p", "detail-empty", "Invoice details appear here when the queue contains a match."));
}

function renderPage(data) {
  page = data;
  const { total, items, counts, limit } = data;
  setCounts(counts);
  byId("invoices").replaceChildren(...items.map(invoiceRow));
  byId("queue-state").hidden = true;
  if (items.length) {
    selectInvoice(items.find((item) => item.invoice_id === selection[source]) || items[0], false);
  } else {
    showEmptyPage(data);
  }
  byId("previous").disabled = data.offset === 0;
  byId("next").disabled = data.offset + limit >= total;
  const range = total ? (data.offset + 1) + "–" + (data.offset + items.length) + " of " + total : "0";
  byId("page-info").textContent = range + (total === 1 ? " invoice" : " invoices");
  byId("status").textContent = "Showing " + byId("page-info").textContent + ".";
}

async function loadPage() {
  if (activeRequest) activeRequest.abort();
  const request = new AbortController();
  activeRequest = request;
  page = null;
  byId("invoices").replaceChildren();
  byId("previous").disabled = byId("next").disabled = true;
  byId("page-info").textContent = "Loading…";
  byId("status").textContent = "Loading invoices.";
  setCounts(null);
  queueMessage("Loading invoices…");
  byId("detail").replaceChildren(element("p", "detail-empty", "Loading invoice details…"));
  const params = new URLSearchParams({ priority: byId("priority").value, limit: pageSize, offset, source });
  const currency = byId("currency").value;
  if (currency) params.set("currency", currency);
  try {
    const response = await fetch("/api/v1/review-queue?" + params, { signal: request.signal, cache: "no-store" });
    if (!response.ok) throw new Error("HTTP " + response.status);
    const result = await response.json();
    if (activeRequest !== request) return;
    if (!result.items.length && offset > 0) {
      offset = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize);
      return loadPage();
    }
    renderPage(result);
  } catch (error) {
    if (activeRequest !== request || request.signal.aborted) return;
    const message = source === "live" ? "Check that the local API is running and database migrations have been applied." : "Check that the local API is running.";
    queueMessage("Couldn’t load the review queue", message, "Try again", loadPage);
    byId("detail").replaceChildren(element("p", "detail-empty", "Invoice details are unavailable."));
    byId("page-info").textContent = "Queue unavailable";
    byId("status").textContent = "Couldn’t load the review queue. " + message;
  }
}

function changeFilters() {
  offset = 0;
  loadPage();
}

function changeSource(value, updateAddress = true) {
  source = value;
  document.querySelector('input[name="source"][value="' + source + '"]').checked = true;
  byId("demo-note").hidden = source !== "demo";
  if (updateAddress) {
    const address = new URL(window.location.href);
    if (source === "demo") address.searchParams.set("source", "demo");
    else address.searchParams.delete("source");
    window.history.replaceState(null, "", address);
  }
  changeFilters();
}

for (const control of document.querySelectorAll('input[name="source"]')) {
  control.addEventListener("change", () => changeSource(control.value));
}
byId("priority").addEventListener("change", changeFilters);
byId("currency").addEventListener("change", changeFilters);
byId("refresh").addEventListener("click", loadPage);
byId("previous").addEventListener("click", () => { if (page) { offset = Math.max(0, offset - page.limit); loadPage(); } });
byId("next").addEventListener("click", () => { if (page) { offset += page.limit; loadPage(); } });
const initialSource = new URLSearchParams(window.location.search).get("source");
changeSource(initialSource === "demo" ? "demo" : "live", false);
