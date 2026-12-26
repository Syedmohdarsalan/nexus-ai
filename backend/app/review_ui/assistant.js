import { appRequest, getSession, syncNavigation } from "./session.js";

const byId = (id) => document.getElementById(id);
const scope = byId("assistant-scope");
const invoice = byId("assistant-invoice");
const question = byId("assistant-question");
const form = byId("assistant-form");
let active = null;

function resetResult() {
  active?.abort();
  active = null;
  byId("assistant-result").hidden = true;
  byId("assistant-answer").replaceChildren();
  byId("answered-question").textContent = "";
  byId("source-list").replaceChildren();
  byId("question-status").textContent = "";
  byId("assistant-submit").disabled = false;
}

function changeContext() {
  resetResult();
  byId("invoice-input-label").hidden = scope.value === "product";
  byId("assistant-id-label").textContent = scope.value === "support" ? "Ticket ID" : "Invoice database ID";
  invoice.value = "";
}

function render(result, asked) {
  byId("answered-question").textContent = asked;
  byId("answer-mode").textContent = result.mode === "agent" ? "AI agent · cited from NEXUS data" : result.mode === "local_model" ? "Local model · source-backed" : "Evidence lookup";
  byId("assistant-answer").replaceChildren(...result.answer.split(/\n\n/).map((paragraph) => {
    const p = document.createElement("p");
    p.textContent = paragraph;
    return p;
  }));
  byId("source-list").replaceChildren(...result.sources.map((source) => {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = source.url;
    link.textContent = source.title;
    item.append(link);
    return item;
  }));
  byId("assistant-result").hidden = false;
  byId("answer-heading").focus();
}

async function ask() {
  if (!form.reportValidity()) return;
  resetResult();
  const request = new AbortController();
  active = request;
  const asked = question.value.trim();
  const status = byId("question-status");
  status.classList.remove("error");
  status.textContent = "Checking sources…";
  byId("assistant-submit").disabled = true;
  try {
    const payload = { question: asked, scope: scope.value };
    if (scope.value !== "product" && invoice.value) {
      if (scope.value === "support") payload.ticket_id = Number(invoice.value);
      else payload.invoice_id = Number(invoice.value);
    }
    const response = await appRequest("/api/v1/assistant/ask", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload), signal: request.signal });
    const result = await response.json();
    if (request.signal.aborted || active !== request) return;
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Check the question and invoice ID, then try again.");
    status.textContent = "";
    render(result, asked);
  } catch (error) {
    if (request.signal.aborted || active !== request) return;
    status.textContent = error.message || "The assistant could not load an answer.";
    status.classList.add("error");
  } finally {
    if (active === request) byId("assistant-submit").disabled = false;
  }
}

form.addEventListener("submit", (event) => { event.preventDefault(); ask(); });
scope.addEventListener("change", changeContext);
for (const button of document.querySelectorAll(".assistant-prompts button")) {
  button.addEventListener("click", () => {
    scope.value = button.dataset.scope;
    changeContext();
    invoice.value = button.dataset.invoice || "";
    question.value = button.textContent.trim();
    ask();
  });
}

window.addEventListener("nexus-signout", () => { resetResult(); question.value = ""; });
window.addEventListener("pagehide", () => active?.abort());
try {
  const [session, response] = await Promise.all([getSession(), appRequest("/api/v1/assistant/status")]);
  syncNavigation(session, "/assistant");
  if (session.authenticated && ["admin", "reviewer", "viewer"].includes(session.user.role)) {
    scope.add(new Option("Staff workspace", "workspace"));
    byId("workspace-prompt").hidden = false;
  }
  if (session.authenticated && session.user.role !== "viewer") {
    scope.add(new Option("Support inbox", "support"));
    byId("support-prompt").hidden = false;
  }
  const state = response.ok ? await response.json() : null;
  byId("engine-status").textContent = state?.engine === "agent" ? "AI agent ready" : state?.available ? "Local model ready" : "Evidence lookup ready";
} catch {
  byId("engine-status").textContent = "Service unavailable";
}
