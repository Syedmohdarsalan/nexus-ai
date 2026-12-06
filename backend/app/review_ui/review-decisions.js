import { appRequest, mayWrite } from "./session.js";

export const reviewStates = { open: "Open", escalated: "Escalated", cleared: "Cleared" };
const field = (id) => document.getElementById(id);
const eventTime = new Intl.DateTimeFormat(undefined, {
  day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short",
});

function node(tag, className, text) {
  const item = document.createElement(tag);
  item.className = className;
  item.textContent = text;
  return item;
}

function historyEntry(event) {
  const entry = node("li", "history-item", "");
  const head = node("div", "event-head", "");
  const state = node("span", "review-badge", reviewStates[event.state]);
  state.dataset.state = event.state;
  const time = node("time", "", eventTime.format(new Date(event.created_at)));
  time.dateTime = event.created_at;
  head.append(state, time);
  entry.append(head, node("strong", "event-reviewer", event.reviewer), node("p", "event-note", event.note));
  const snapshot = node("details", "snapshot", "");
  const assessment = event.assessment;
  const priority = { high: "High priority", review: "Needs review", routine: "Routine" }[assessment.priority];
  snapshot.append(node("summary", "", "Assessment at decision"), node("p", "", priority + " · Rule policy " + assessment.policy_version));
  for (const flag of assessment.flags) snapshot.append(node("p", "", flag.title + " — " + flag.explanation));
  if (!assessment.flags.length) snapshot.append(node("p", "", "No rules triggered."));
  entry.append(snapshot);
  return entry;
}

export function createDecisionPanel(onSaved) {
  const form = field("decision-form");
  const stateInput = field("decision-state");
  const reviewer = field("reviewer");
  const note = field("review-note");
  const save = field("save-decision");
  const drafts = new Map();
  let current = null;
  let historyRequest = null;
  let user = null;
  // Remove drafts written by the earlier local prototype. New drafts live only in this page.
  try {
    for (const name of Object.keys(sessionStorage)) {
      if (name.startsWith("nexus.invoice-review.draft.")) sessionStorage.removeItem(name);
    }
  } catch { /* Storage may be disabled. */ }

  function matches(source, id) {
    return current?.source === source && current.invoice.invoice_id === id;
  }

  function getDraft(id) {
    if (drafts.has(id)) return drafts.get(id);
    const draft = { state: "", note: "", base: null, attempt: null };
    drafts.set(id, draft);
    return draft;
  }

  function finish(id, draft) {
    if (drafts.get(id) !== draft) return false;
    drafts.delete(id);
    return true;
  }

  function message(text = "", warning = false) {
    const line = field("decision-message");
    line.textContent = text;
    line.hidden = !text;
    line.classList.toggle("warning", warning);
  }

  function redrawForm() {
    if (!current) return;
    const live = current.source === "live";
    const status = current.history?.state ?? current.invoice.review_state;
    const badge = field("current-state");
    badge.textContent = reviewStates[status];
    badge.dataset.state = status;
    const editable = live && mayWrite(user);
    field("demo-readonly").hidden = editable;
    field("demo-readonly").textContent = live ? "Your viewer account can read decisions and their history." : "These sample decisions are read-only.";
    form.hidden = !editable;
    field("use-latest").hidden = true;
    message();
    if (!editable) return;
    const draft = getDraft(current.invoice.invoice_id);
    const stale = current.history && draft.base !== null && (draft.base !== current.history.version || draft.conflict);
    for (const option of stateInput.options) option.disabled = option.value === status;
    stateInput.value = draft.state;
    reviewer.value = user.username;
    note.value = draft.note;
    field("note-length").textContent = note.value.length + " / 1,000";
    // An unconfirmed write keeps its original body until the service confirms it.
    const locked = Boolean(draft.attempt);
    for (const control of [stateInput, note]) control.disabled = locked;
    save.disabled = Boolean(draft.sending) || (!draft.attempt && (!current.history || stale));
    save.textContent = draft.sending ? "Saving…" : draft.attempt ? "Retry same decision" : "Save decision";
    if (draft.sending) message("Saving the decision…");
    else if (draft.attempt) message("The save is unconfirmed. Retry the same decision to check whether it was recorded.", true);
    else if (stale) {
      message("The review changed while you were editing. Read the latest decision below, then update your draft to use it.", true);
      field("use-latest").hidden = false;
    } else if (draft.error) message(draft.error, true);
    else if (current.success) message(current.success);
  }

  function renderHistory(context) {
    const history = context.history;
    field("history-count").textContent = history.events.length;
    field("event-list").replaceChildren(...history.events.map(historyEntry));
    field("history-status").textContent = history.events.length ? "" : "No decisions have been recorded for this invoice.";
    field("retry-history").hidden = true;
    redrawForm();
  }

  async function loadHistory(context) {
    historyRequest?.abort();
    const request = new AbortController();
    historyRequest = request;
    field("retry-history").hidden = true;
    field("history-status").textContent = "Loading decision history…";
    try {
      const response = await appRequest(context.url, { signal: request.signal });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const history = await response.json();
      if (current !== context || historyRequest !== request) return;
      context.history = history;
      if (context.source === "live" && mayWrite(user)) {
        const id = context.invoice.invoice_id;
        const draft = getDraft(id);
        const found = draft.attempt && history.events.find((event) => event.request_id === draft.attempt.request_id);
        if (found && finish(id, draft)) {
          context.success = "Decision recorded.";
          onSaved(context.invoice, found.state);
        }
      }
      renderHistory(context);
    } catch {
      if (current !== context || request.signal.aborted) return;
      field("history-status").textContent = "Decision history could not be loaded.";
      field("retry-history").hidden = false;
      redrawForm();
    }
  }

  function edit() {
    if (current?.source !== "live" || !mayWrite(user)) return;
    const id = current.invoice.invoice_id;
    const draft = getDraft(id);
    draft.base ??= current.history?.version ?? current.invoice.review_version;
    draft.state = stateInput.value;
    draft.note = note.value;
    draft.error = "";
    current.success = "";
    note.setCustomValidity("");
    field("note-length").textContent = note.value.length + " / 1,000";
  }

  async function submit(event) {
    event.preventDefault();
    const context = current;
    if (context?.source !== "live" || !mayWrite(user)) return;
    const id = context.invoice.invoice_id;
    const draft = getDraft(id);
    if (draft.sending) return;
    if (!draft.attempt) {
      if (!context.history || draft.conflict || draft.base !== context.history.version) return;
      note.setCustomValidity(note.value.trim() ? "" : "Enter a note with at least one visible character.");
      if (!form.reportValidity()) return;
      draft.attempt = {
        state: draft.state, reviewer: user.username, note: draft.note.trim(),
        expected_version: draft.base, request_id: crypto.randomUUID(),
      };
    }
    draft.sending = true;
    redrawForm();
    try {
      const response = await appRequest(context.url, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(draft.attempt),
      });
      if (response.ok) {
        const saved = await response.json();
        if (!finish(id, draft)) return;
        if (matches("live", id)) {
          current.success = "Decision recorded.";
          current.history = null;
          current.invoice.review_state = saved.state;
          current.invoice.review_version = saved.version;
          redrawForm();
          loadHistory(current);
        }
        onSaved(context.invoice, saved.state);
        return;
      }
      if (response.status === 409) {
        draft.attempt = null;
        draft.conflict = true;
        if (matches("live", id)) {
          current.history = null;
          message("The review changed. Your draft is saved while we reload the history.", true);
          loadHistory(current);
        }
      } else if (response.status >= 400 && response.status < 500) {
        draft.attempt = null;
        draft.error = "The decision was rejected (HTTP " + response.status + "). Check the fields and try again.";
      }
    } catch {
      // A transport failure can happen after the server commits. Keep the original attempt for replay.
    } finally {
      draft.sending = false;
      if (drafts.get(id) === draft) {
        if (matches("live", id)) redrawForm();
      }
    }
  }

  form.addEventListener("input", edit);
  form.addEventListener("submit", submit);
  field("use-latest").addEventListener("click", () => {
    if (!current?.history || current.source !== "live") return;
    const id = current.invoice.invoice_id;
    const draft = getDraft(id);
    draft.base = current.history.version;
    draft.conflict = false;
    if (draft.state === current.history.state) draft.state = "";
    redrawForm();
    stateInput.focus();
  });
  field("retry-history").addEventListener("click", () => { if (current) loadHistory(current); });

  function setUser(nextUser) {
    if (user?.id !== nextUser?.id || user?.role !== nextUser?.role) {
      historyRequest?.abort();
      drafts.clear();
      current = null;
      form.reset();
      field("event-list").replaceChildren();
      field("review-workflow").hidden = true;
    }
    user = nextUser;
  }
  window.addEventListener("nexus-signout", () => setUser(null));
  return {
    setUser,
    matches,
    open(source, invoice) {
      current = { source, invoice, history: null, url: "/api/v1/invoices/" + invoice.invoice_id + "/reviews?source=" + source };
      field("review-workflow").hidden = false;
      field("event-list").replaceChildren();
      field("history-count").textContent = "";
      for (const input of [reviewer, note]) input.setCustomValidity("");
      redrawForm();
      loadHistory(current);
    },
    clear() {
      historyRequest?.abort();
      current = null;
      field("review-workflow").hidden = true;
    },
  };
}
