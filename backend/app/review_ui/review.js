import { createDecisionPanel, reviewStates } from "./review-decisions.js";
import { mountScenario } from "./payment-scenario.js";
import { getSession, signIn, syncNavigation, accountUrl, appRequest, accessProblem } from "./session.js";

const byId = (id) => document.getElementById(id);
const priorities = { high: "High", review: "Review", routine: "Routine" };
const priorityNames = { high: "high-priority", review: "review-priority", routine: "routine", flagged: "flagged" };
const pageSize = 8;
const selection = { live: null, demo: null };
let source = "live";
let offset = 0;
let page = null;
let activeRequest = null;
let linkedInvoiceId = null;
let openingLinkedInvoice = false;
const compactLayout = window.matchMedia("(max-width: 850px)");
const workflow = createDecisionPanel(onDecisionSaved);
let accountSession;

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
  mountScenario(detail, { invoiceId: invoice.invoice_id, source });
}

function markSelected(invoice) {
  for (const row of byId("invoices").querySelectorAll("button")) {
    if (row.dataset.id === String(invoice.invoice_id)) row.setAttribute("aria-current", "true");
    else row.removeAttribute("aria-current");
  }
}

function selectInvoice(invoice, moveToDetail) {
  if (moveToDetail && linkedInvoiceId !== null && linkedInvoiceId !== invoice.invoice_id) clearInvoiceLink();
  selection[source] = invoice.invoice_id;
  markSelected(invoice);
  renderDetail(invoice);
  workflow.open(source, invoice);
  if (moveToDetail && compactLayout.matches) {
    byId("main").dataset.view = "detail";
    byId("detail-title").focus();
  }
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
  const statuses = element("span", "row-statuses");
  const state = element("span", "review-badge", reviewStates[invoice.review_state]);
  state.dataset.state = invoice.review_state;
  statuses.append(priorityBadge(invoice.priority), state);
  button.append(identity, element("span", "amount", money(invoice.amount_minor, invoice.currency)), statuses, chevron);
  button.addEventListener("click", () => selectInvoice(invoice, true));
  entry.append(button);
  return entry;
}

function setCounts(counts) {
  const total = counts ? Object.values(counts).reduce((sum, value) => sum + value, 0) : 0;
  for (const key of Object.keys(priorities)) {
    const count = byId("count-" + key);
    const card = count.closest("button");
    const share = total ? counts[key] / total : 0;
    count.textContent = counts ? counts[key].toLocaleString("en-US") : "—";
    card.querySelector("progress").value = share;
    card.querySelector("small").textContent = counts ? share.toLocaleString("en-US", { style: "percent", maximumFractionDigits: 1 }) + " of invoices" : "Loading…";
    card.setAttribute("aria-pressed", String(byId("priority").value === key));
    card.disabled = !counts;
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
  if (byId("review-state").value !== "all") {
    queueMessage("No matching invoices", "This view has no invoices in the selected review state.", "Show all states", () => {
      byId("review-state").value = "all";
      changeFilters();
    });
  } else if (hasOtherPriorities && priority !== "all") {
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
    queueMessage("Your local queue is empty", "Import an invoice CSV to start a review, or explore the read-only demo.", "View demo invoices", () => changeSource("demo"));
    const intake = element("a", "state-action intake-action", "Import CSV");
    intake.href = "/intake";
    const action = byId("queue-state").querySelector("button");
    action.before(intake);
  } else {
    queueMessage("No matching demo invoices", "Choose another priority to see more of the sample dataset.");
  }
  byId("detail").replaceChildren(element("p", "detail-empty", "Invoice details appear here when the queue contains a match."));
}

function renderPage(data, keepInspector, linkedInvoice) {
  page = data;
  const { total, items, counts, limit } = data;
  setCounts(counts);
  byId("invoices").replaceChildren(...items.map(invoiceRow));
  byId("queue-state").hidden = true;
  const previousId = selection[source];
  if (items.length || linkedInvoice) {
    const selected = linkedInvoice || items.find((item) => item.invoice_id === previousId);
    if (keepInspector && selected && workflow.matches(source, selected.invoice_id)) {
      markSelected(selected);
    } else {
      if (!selected && previousId !== null) backToQueue(false);
      selectInvoice(selected || items[0], Boolean(linkedInvoice && openingLinkedInvoice));
    }
    openingLinkedInvoice = false;
  } else {
    workflow.clear();
    backToQueue(false);
    showEmptyPage(data);
  }
  byId("previous").disabled = data.offset === 0;
  byId("next").disabled = data.offset + limit >= total;
  const range = total ? (data.offset + 1) + "–" + (data.offset + items.length) + " of " + total : "0";
  byId("page-info").textContent = range + (total === 1 ? " invoice" : " invoices");
  byId("status").textContent = "Showing " + byId("page-info").textContent + ".";
}

async function loadPage(keepInspector = false) {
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
  if (!keepInspector) {
    workflow.clear();
    byId("detail").replaceChildren(element("p", "detail-empty", "Loading invoice details…"));
  }
  const params = new URLSearchParams({ priority: byId("priority").value, review_state: byId("review-state").value, limit: pageSize, offset, source });
  const currency = byId("currency").value;
  if (currency) params.set("currency", currency);
  try {
    const response = await appRequest("/api/v1/review-queue?" + params, { signal: request.signal });
    if (!response.ok) throw new Error("HTTP " + response.status);
    const result = await response.json();
    if (activeRequest !== request) return;
    if (!result.items.length && offset > 0) {
      offset = Math.max(0, Math.floor((result.total - 1) / pageSize) * pageSize);
      return loadPage(keepInspector);
    }
    let linkedInvoice;
    if (linkedInvoiceId !== null && source === "live") {
      linkedInvoice = result.items.find((item) => item.invoice_id === linkedInvoiceId);
      if (!linkedInvoice) {
        const assessment = await appRequest("/api/v1/invoices/" + linkedInvoiceId + "/risk", { signal: request.signal });
        if (assessment.ok) linkedInvoice = await assessment.json();
        else if (assessment.status !== 404) throw new Error("HTTP " + assessment.status);
        if (activeRequest !== request) return;
        if (!linkedInvoice) {
          const notice = byId("save-notice");
          notice.textContent = "The linked invoice could not be found in the local database.";
          notice.hidden = false;
        }
      }
      if (!linkedInvoice || !eligibleForFilters(linkedInvoice)) {
        linkedInvoice = null;
        clearInvoiceLink();
      }
    }
    renderPage(result, keepInspector, linkedInvoice);
  } catch (error) {
    if (activeRequest !== request || request.signal.aborted) return;
    const message = source === "live" ? "Check that the local API is running and database migrations have been applied." : "Check that the local API is running.";
    queueMessage("Couldn’t load the review queue", message, "Try again", () => loadPage());
    if (!keepInspector) {
      byId("detail").replaceChildren(element("p", "detail-empty", "Invoice details are unavailable."));
      backToQueue(false);
    }
    byId("page-info").textContent = "Queue unavailable";
    byId("status").textContent = "Couldn’t load the review queue. " + message;
  }
}

function changeFilters() {
  byId("save-notice").hidden = true;
  backToQueue(false);
  offset = 0;
  loadPage();
}

function backToQueue(focusRow = true) {
  byId("main").dataset.view = "queue";
  if (focusRow) {
    const row = byId("invoices").querySelector('[aria-current="true"]');
    (row || byId("queue-title")).focus();
  }
}

function onDecisionSaved(invoice, state) {
  if (source !== "live") return;
  const notice = byId("save-notice");
  notice.textContent = invoice.invoice_number + " was marked " + reviewStates[state].toLowerCase() + ".";
  notice.hidden = false;
  loadPage(true);
}

function clearInvoiceLink() {
  linkedInvoiceId = null;
  openingLinkedInvoice = false;
  const address = new URL(window.location.href);
  if (address.searchParams.has("invoice_id")) {
    address.searchParams.delete("invoice_id");
    window.history.replaceState(null, "", address);
  }
}

function eligibleForFilters(invoice) {
  const priority = byId("priority").value;
  const currency = byId("currency").value;
  const state = byId("review-state").value;
  return (!currency || currency === invoice.currency) && (state === "all" || state === invoice.review_state)
    && (priority === "all" || priority === invoice.priority || (priority === "flagged" && invoice.flags.length > 0));
}

function changeSource(value, updateAddress = true) {
  if (value === "live" && accountSession?.user?.role === "customer") return;
  if (value === "live" && !accountSession?.authenticated) {
    const next = new URL(location.href);
    next.searchParams.set("source", "live");
    signIn(next.pathname + next.search);
    return;
  }
  if (source !== value) clearInvoiceLink();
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
for (const card of document.querySelectorAll("button[data-priority]")) {
  card.addEventListener("click", () => {
    const filter = byId("priority");
    filter.value = filter.value === card.dataset.priority ? "all" : card.dataset.priority;
    changeFilters();
  });
}
byId("currency").addEventListener("change", changeFilters);
byId("review-state").addEventListener("change", changeFilters);
byId("refresh").addEventListener("click", () => loadPage());
byId("back-to-queue").addEventListener("click", () => backToQueue());
window.addEventListener("pagehide", () => {
  activeRequest?.abort();
  workflow.clear();
});
byId("previous").addEventListener("click", () => { if (page) { clearInvoiceLink(); offset = Math.max(0, offset - page.limit); loadPage(); } });
byId("next").addEventListener("click", () => { if (page) { clearInvoiceLink(); offset += page.limit; loadPage(); } });
const initialParams = new URLSearchParams(window.location.search);
const initialSource = initialParams.get("source");
if (initialParams.get("priority") === "all") byId("priority").value = "all";
const idParam = initialParams.get("invoice_id") || "";
if (initialSource !== "demo" && /^\d+$/.test(idParam) && Number.isSafeInteger(Number(idParam)) && Number(idParam) > 0) {
  linkedInvoiceId = Number(idParam);
  openingLinkedInvoice = true;
}
async function start() {
  try {
    accountSession = await getSession();
    const liveLink = new URL(location.href);
    liveLink.searchParams.set("source", "live");
    const livePath = liveLink.pathname + liveLink.search;
    syncNavigation(accountSession, livePath);
    workflow.setUser(accountSession.user);
    const demoAccount = byId("demo-account");
    demoAccount.href = accountUrl(livePath);
    demoAccount.hidden = accountSession.authenticated;
    if (accountSession.setup_required) demoAccount.textContent = "Set up the local workspace →";
    if (!accountSession.authenticated && (initialSource === "live" || linkedInvoiceId !== null)) {
      signIn(livePath);
      return;
    }
    const customer = accountSession.user?.role === "customer";
    if (customer) {
      document.querySelector('input[value="live"]').disabled = true;
      document.querySelector(".sources").title = "Customer accounts can explore the demo dataset.";
      clearInvoiceLink();
    }
    const useDemo = customer || initialSource === "demo" || !accountSession.authenticated;
    changeSource(useDemo ? "demo" : "live", false);
  } catch {
    document.querySelector(".review-layout").hidden = true;
    document.querySelector(".metrics").hidden = true;
    document.querySelector(".sources").hidden = true;
    accessProblem("Reconnect to the local service to load this workspace.");
  }
}
start();
