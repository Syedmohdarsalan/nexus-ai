import { appRequest, getSession, syncNavigation, safeNext, accountChanged, accessProblem } from "./session.js";

const field = (id) => document.getElementById(id);
const roles = { viewer: "Viewer", reviewer: "Reviewer", admin: "Administrator" };
const authPath = "/api/v1/auth";
let account;

function el(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function feedback(target, text, error = false) {
  target.textContent = text;
  target.classList.toggle("error", error);
}

async function write(path, payload, method = "POST") {
  const options = { method };
  if (payload !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  const response = await appRequest(authPath + path, options);
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(typeof result.detail === "string" ? result.detail : "Check the fields and try again.");
  }
  return response.status === 204 ? null : response.json();
}

function validName(input) {
  input.setCustomValidity(/^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$/.test(input.value.trim())
    ? "" : "Use 3–64 characters. Start with a letter or digit, then use letters, digits, periods, underscores or hyphens.");
  return input.reportValidity();
}

function busy(form, working) {
  form.setAttribute("aria-busy", String(working));
  for (const control of form.elements) control.disabled = working;
}

function roleSelect(value) {
  const select = el("select");
  for (const [id, title] of Object.entries(roles)) select.add(new Option(title, id, false, value === id));
  return select;
}

function renderMember(member) {
  const row = el("li", "member");
  row.dataset.userId = member.id;
  const info = el("div", "member-info");
  info.append(el("strong", "", member.username), el("span", "", roles[member.role]));
  const enabled = el("span", "member-state", member.enabled ? "Active" : "Disabled");
  enabled.dataset.enabled = member.enabled;
  const details = el("details", "member-edit");
  const summary = el("summary", "", "Manage");
  summary.setAttribute("aria-label", "Manage access for " + member.username);
  const editor = el("form", "account-form member-form");
  const roleLabel = el("label", "", "Role");
  const role = roleSelect(member.role);
  roleLabel.append(role);
  const statusLabel = el("label", "", "Access");
  const access = el("select");
  access.add(new Option("Active", "active", false, member.enabled));
  access.add(new Option("Disabled", "disabled", false, !member.enabled));
  statusLabel.append(access);
  const save = el("button", "secondary-button", "Save access");
  save.type = "submit";
  const result = el("p", "form-status", "");
  result.setAttribute("role", "status");
  editor.append(roleLabel, statusLabel, save, result);
  editor.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    const changedRole = role.value;
    const isEnabled = access.value === "active";
    if (member.role === changedRole && member.enabled === isEnabled) {
      feedback(result, "Access is up to date.");
      return;
    }
    busy(editor, true);
    try {
      const updated = await write("/users/" + member.id, { role: changedRole, enabled: isEnabled }, "PATCH");
      if (updated.id === account.user.id) {
        accountChanged();
        location.replace("/account");
        return;
      }
      member = updated;
      info.lastChild.textContent = roles[updated.role];
      enabled.textContent = updated.enabled ? "Active" : "Disabled";
      enabled.dataset.enabled = updated.enabled;
      feedback(result, "Access updated.");
    } catch (error) { feedback(result, error.message || "The change could not be saved.", true); }
    finally { busy(editor, false); }
  });
  details.append(summary, editor);
  row.append(info, enabled, details);
  return row;
}

async function loadTeam() {
  const message = field("team-status");
  field("retry-members").hidden = true;
  feedback(message, "Loading team members…");
  try {
    const response = await appRequest(authPath + "/users");
    if (!response.ok) throw new Error("Team members could not be loaded.");
    const members = await response.json();
    field("team-list").replaceChildren(...members.map(renderMember));
    field("member-count").textContent = members.length;
    feedback(message, "");
  } catch (error) {
    feedback(message, error.message || "Team members could not be loaded.", true);
    field("retry-members").hidden = false;
  }
}

function display(session) {
  account = session;
  syncNavigation(session);
  field("anonymous").hidden = session.authenticated;
  field("signed-in").hidden = !session.authenticated;
  field("team").hidden = session.user?.role !== "admin";
  if (session.authenticated) {
    const admin = session.user.role === "admin";
    field("account-title").textContent = admin ? "Team access" : "Your account";
    field("account-subtitle").textContent = admin ? "Manage the people who can access this workspace." : "Your signed-in identity and workspace access.";
    field("identity-title").textContent = session.user.username;
    field("identity-role").textContent = roles[session.user.role];
    field("user-monogram").textContent = Array.from(session.user.username).slice(0, 2).join("").toUpperCase();
    if (admin) loadTeam();
    return;
  }
  const setup = session.setup_required;
  field("account-title").textContent = setup ? "Set up your workspace" : "Sign in";
  field("account-subtitle").textContent = setup ? "Create the first administrator account for this local workspace." : "Open your local invoice workspace with your team credentials.";
  field("auth-title").textContent = setup ? "Administrator credentials" : "Workspace credentials";
  field("auth-submit").textContent = setup ? "Create administrator account" : "Sign in";
  field("auth-password").autocomplete = setup ? "new-password" : "current-password";
  field("auth-password").minLength = setup ? 15 : 1;
  field("auth-password").maxLength = 128;
  field("setup-username-hint").hidden = field("setup-password-hint").hidden = !setup;
}

field("auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!account || field("auth-submit").disabled) return;
  const name = field("auth-username");
  if (account.setup_required && !validName(name)) return;
  const payload = { username: name.value.trim(), password: field("auth-password").value };
  busy(form, true);
  feedback(field("auth-status"), account.setup_required ? "Creating the account…" : "Signing in…");
  try {
    const session = await write(account.setup_required ? "/setup" : "/login", payload);
    field("auth-password").value = "";
    accountChanged();
    const next = safeNext(new URLSearchParams(location.search).get("next"));
    if (next) { location.replace(next); return; }
    feedback(field("auth-status"), "");
    display(session);
    field("account-title").tabIndex = -1;
    field("account-title").focus();
  } catch (error) { feedback(field("auth-status"), error.message || "Could not sign in.", true); }
  finally { busy(form, false); }
});

field("team-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (account?.user?.role !== "admin" || field("team-submit").disabled || !validName(field("team-username"))) return;
  const payload = { username: field("team-username").value.trim(), password: field("team-password").value, role: field("team-role").value };
  busy(form, true);
  feedback(field("create-status"), "Creating account…");
  try {
    const created = await write("/users", payload);
    form.reset();
    feedback(field("create-status"), "Created the " + roles[created.role].toLowerCase() + " account for " + created.username + ".");
    await loadTeam();
  } catch (error) { feedback(field("create-status"), error.message || "The account could not be created.", true); }
  finally { busy(form, false); }
});

for (const id of ["auth-username", "team-username"]) field(id).addEventListener("input", () => field(id).setCustomValidity(""));
field("retry-members").addEventListener("click", loadTeam);
field("sign-out").addEventListener("click", async () => {
  field("sign-out").disabled = true;
  try {
    await write("/logout");
    document.documentElement.classList.add("session-suspended");
    accountChanged();
    location.replace("/review?source=demo");
  } catch (error) { feedback(field("signout-status"), error.message || "Sign-out could not be confirmed.", true); }
  finally { field("sign-out").disabled = false; }
});

try {
  const session = await getSession();
  const next = safeNext(new URLSearchParams(location.search).get("next"));
  if (session.authenticated && next) location.replace(next);
  else display(session);
} catch {
  field("account-subtitle").textContent = "Workspace access";
  accessProblem("Reconnect to the local service to sign in or manage team access.");
}
