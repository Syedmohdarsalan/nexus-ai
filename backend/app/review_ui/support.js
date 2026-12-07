import { appRequest, getSession, syncNavigation } from "./session.js";

const field = (id) => document.getElementById(id);
const api = "/api/v1/support/tickets";
const pageSize = 10;
let user, ticket, selectedId, listRequest, detailRequest;
let offset = 0;
let writing = false;
let active = true;
const drafts = new Map();
const submissions = new Map();

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function request(path, method = "GET", payload, signal) {
  const options = { method, signal };
  if (payload) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  const response = await appRequest(api + path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : "Check the fields and try again.");
  return body;
}

function setNotice(message) { field("notice").textContent = message; }

function renderDetail(result) {
  ticket = result;
  field("ticket-title").textContent = result.subject;
  field("detail-note").textContent = "Ticket #" + result.id + " · " + result.customer + " · " + result.status;
  field("messages").replaceChildren(...result.messages.map((message) => {
    const item = node("li");
    const timestamp = new Date(message.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
    item.append(node("span", message.author + " · " + message.author_role + " · " + timestamp, "support-meta"),
      node("p", message.message));
    return item;
  }));
  field("reply-text").value = drafts.get(result.id) || "";
  field("reply-form").hidden = result.status !== "open";
  const change = field("change-state");
  change.hidden = user.role === "customer";
  change.textContent = result.status === "open" ? "Close ticket" : "Reopen ticket";
}

async function selectTicket(id, focus = false) {
  if (writing || !active) return;
  selectedId = id;
  ticket = null;
  field("messages").replaceChildren();
  field("reply-form").hidden = field("change-state").hidden = true;
  field("ticket-title").textContent = "Conversation";
  field("detail-note").textContent = id ? "Loading conversation…" : "Select a ticket to read its conversation.";
  field("reply-form").querySelector(".support-feedback").textContent = "";
  for (const button of field("tickets").querySelectorAll("button")) {
    button.setAttribute("aria-current", String(Number(button.dataset.id) === id));
  }
  detailRequest?.abort();
  if (!id) return;
  const token = new AbortController();
  detailRequest = token;
  try {
    const result = await request("/" + id, "GET", undefined, token.signal);
    if (token.signal.aborted || !active) return;
    renderDetail(result);
    if (focus) field("ticket-title").focus();
  } catch (error) {
    if (!token.signal.aborted && active) field("detail-note").textContent = error.message;
  }
}

async function loadList(preferred = selectedId, focus = false) {
  listRequest?.abort();
  const token = new AbortController();
  listRequest = token;
  const params = new URLSearchParams({ offset, limit: pageSize });
  if (field("filter").value) params.set("status", field("filter").value);
  try {
    const result = await request("?" + params, "GET", undefined, token.signal);
    if (token.signal.aborted || !active) return;
    if (!result.items.length && offset > 0) { offset = 0; return loadList(preferred, focus); }
    field("tickets").replaceChildren(...result.items.map((row) => {
      const li = node("li");
      const button = node("button");
      button.type = "button";
      button.dataset.id = row.id;
      button.append(node("strong", row.subject), node("span", "#" + row.id + " · " + row.customer + " · " + row.status));
      button.addEventListener("click", () => selectTicket(row.id, true));
      li.append(button);
      return li;
    }));
    field("empty").hidden = result.total > 0;
    field("empty").textContent = "No tickets match this view.";
    field("range").textContent = result.total ? (offset + 1) + "–" + (offset + result.items.length) + " of " + result.total : "0 tickets";
    field("previous").disabled = offset === 0;
    field("next").disabled = offset + pageSize >= result.total;
    setNotice("");
    const chosen = result.items.find((item) => item.id === preferred) || result.items[0];
    await selectTicket(chosen?.id, focus);
  } catch (error) { if (!token.signal.aborted && active) setNotice(error.message + " Select Refresh to try again."); }
}

function payloadFor(key, body) {
  const previous = submissions.get(key);
  const signature = JSON.stringify(body);
  if (!previous || previous.signature !== signature) submissions.set(key, { signature, id: crypto.randomUUID() });
  return { ...body, request_id: submissions.get(key).id };
}

function setBusy(busy) {
  writing = busy;
  field("inbox").inert = busy;
  field("inbox").setAttribute("aria-busy", String(busy));
}

async function send(event) {
  event.preventDefault();
  if (writing || !active) return;
  const form = event.currentTarget;
  const creating = form.id === "new-ticket";
  const key = creating ? "new" : selectedId;
  const feedback = form.querySelector(".support-feedback");
  const body = { message: field(creating ? "opening-message" : "reply-text").value.trim() };
  if (creating) body.subject = field("subject").value.trim();
  if (!body.message || creating && !body.subject) { feedback.textContent = "Complete each field before sending."; return; }
  const payload = payloadFor(key, body);
  setBusy(true);
  feedback.textContent = "Sending…";
  try {
    const saved = await request(creating ? "" : "/" + selectedId + "/replies", "POST", payload);
    if (!active) return;
    submissions.delete(key);
    if (!creating) drafts.delete(saved.id);
    form.reset();
    feedback.textContent = "";
    if (creating) field("composer").open = false;
    field("filter").value = "";
    offset = 0;
    setBusy(false);
    await loadList(saved.id, true);
  } catch (error) { if (active) feedback.textContent = error.message + " You can retry this submission."; }
  finally { setBusy(false); }
}

field("new-ticket").addEventListener("submit", send);
field("reply-form").addEventListener("submit", send);
field("reply-text").addEventListener("input", () => { if (ticket) drafts.set(ticket.id, field("reply-text").value); });
field("refresh").addEventListener("click", () => loadList());
field("filter").addEventListener("change", () => { offset = 0; loadList(); });
field("previous").addEventListener("click", () => { offset = Math.max(0, offset - pageSize); loadList(); });
field("next").addEventListener("click", () => { offset += pageSize; loadList(); });
field("change-state").addEventListener("click", async () => {
  if (!ticket || writing || !active) return;
  setBusy(true);
  try {
    const saved = await request("/" + ticket.id, "PATCH", { status: ticket.status === "open" ? "closed" : "open" });
    if (!active) return;
    setBusy(false);
    await loadList(saved.id);
  } catch (error) { if (active) setNotice(error.message); }
  finally { setBusy(false); }
});

window.addEventListener("nexus-signout", () => {
  active = false;
  listRequest?.abort();
  detailRequest?.abort();
  drafts.clear();
  submissions.clear();
  field("inbox").replaceChildren();
  field("inbox").hidden = true;
});

try {
  const session = await getSession();
  syncNavigation(session, "/support");
  user = session.user;
  if (!user) {
    setNotice("");
    field("guest").hidden = false;
  } else if (user.role === "viewer") {
    setNotice("Your viewer account can read the invoice workspace. Support conversations are available to customers and support staff.");
  } else {
    field("inbox").hidden = false;
    field("composer").hidden = user.role !== "customer";
    field("tickets-title").textContent = user.role === "customer" ? "Your tickets" : "Support inbox";
    field("subtitle").textContent = user.role === "customer" ? "Open a private ticket and follow replies from the team." : "Respond to customers and manage open tickets.";
    await loadList();
  }
} catch { setNotice("Support is temporarily unavailable. Reload the page to try again."); }
