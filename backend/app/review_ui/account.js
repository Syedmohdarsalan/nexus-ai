import { appRequest, getSession, syncNavigation, safeNext, accountChanged, accessProblem } from "./session.js";

const field = (id) => document.getElementById(id);
const roles = { viewer: "Viewer", reviewer: "Reviewer", admin: "Administrator", customer: "Customer" };
const authPath = "/api/v1/auth";
let account;
let mode = "signin";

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
  for (const [id, title] of Object.entries(roles)) {
    if ((value === "customer") === (id === "customer")) select.add(new Option(title, id, false, value === id));
  }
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
  if (member.role !== "customer") editor.append(roleLabel);
  editor.append(statusLabel, save, result);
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
      const changes = { enabled: isEnabled };
      if (member.role !== "customer") changes.role = changedRole;
      const updated = await write("/users/" + member.id, changes, "PATCH");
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

async function loadSettings() {
  const toggle = field("signup-enabled");
  const status = field("settings-status");
  toggle.disabled = true;
  try {
    const response = await appRequest(authPath + "/settings");
    if (!response.ok) throw new Error("Workspace settings could not be loaded.");
    toggle.checked = (await response.json()).signup_enabled;
    toggle.disabled = false;
    feedback(status, "");
  } catch (error) { feedback(status, error.message, true); }
}

field("signup-enabled").addEventListener("change", async () => {
  const toggle = field("signup-enabled");
  const wanted = toggle.checked;
  toggle.disabled = true;
  try {
    const saved = await write("/settings", { signup_enabled: wanted }, "PATCH");
    toggle.checked = saved.signup_enabled;
    feedback(field("settings-status"), saved.signup_enabled ? "Customers can create accounts." : "Customer sign-up is off.");
  } catch (error) {
    toggle.checked = !wanted;
    feedback(field("settings-status"), error.message || "The setting could not be saved.", true);
  } finally { toggle.disabled = false; }
});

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
    field("customer-support").hidden = session.user.role !== "customer";
    field("user-monogram").textContent = Array.from(session.user.username).slice(0, 2).join("").toUpperCase();
    if (admin) { loadTeam(); loadSettings(); }
    return;
  }
  const params = new URLSearchParams(location.search);
  mode = params.get("mode") || (session.setup_required ? "setup" : "signin");
  const signupClosed = mode === "signup" && session.signup_enabled === false;
  if (!["signup", "signin", "setup"].includes(mode) || (mode === "setup" && !session.setup_required) || signupClosed) mode = "signin";
  field("auth-form").querySelector(".signup-closed")?.remove();
  if (signupClosed) field("auth-form").append(el("p", "signup-closed", "New customer sign-up is turned off for this workspace. Ask an administrator to create your account."));
  const setup = mode === "setup";
  const signup = mode === "signup";
  field("account-title").textContent = setup ? "Set up your workspace" : signup ? "Create a customer account" : "Sign in";
  field("account-subtitle").textContent = setup ? "Create the first administrator account for this local workspace." :
    signup ? "Start a private support conversation and follow replies from the team." : "Use your existing customer or team account.";
  field("auth-title").textContent = setup ? "Administrator credentials" : signup ? "Customer credentials" : "Account credentials";
  const choices = [["signin", "Existing account"]];
  if (session.signup_enabled !== false) choices.push(["signup", "New customer"]);
  if (session.setup_required) choices.push(["setup", "First administrator"]);
  field("auth-modes").replaceChildren(...choices.map(([value, title]) => {
    const link = el("a", "", title);
    const address = new URLSearchParams({ mode: value });
    const next = safeNext(params.get("next"));
    if (next) address.set("next", next);
    link.href = "/account?" + address;
    if (mode === value) link.setAttribute("aria-current", "page");
    return link;
  }));
  field("auth-submit").textContent = setup ? "Create administrator account" : signup ? "Create customer account" : "Sign in";
  field("auth-password").autocomplete = mode !== "signin" ? "new-password" : "current-password";
  field("auth-password").minLength = mode !== "signin" ? 15 : 1;
  field("auth-password").maxLength = 128;
  field("setup-username-hint").hidden = field("setup-password-hint").hidden = mode === "signin";
  const needsCode = setup && session.setup_code_required === true;
  field("setup-code-row").hidden = field("setup-code-hint").hidden = !needsCode;
  field("auth-setup-code").required = needsCode;
  if (setup) field("account-subtitle").textContent = needsCode ?
    "Create the first administrator. You need the setup code from the server settings." :
    "Create the first administrator account for this local workspace.";
}

field("auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!account || field("auth-submit").disabled) return;
  const name = field("auth-username");
  if (mode !== "signin" && !validName(name)) return;
  const payload = { username: name.value.trim(), password: field("auth-password").value };
  if (mode === "setup" && !field("setup-code-row").hidden) payload.setup_code = field("auth-setup-code").value;
  busy(form, true);
  feedback(field("auth-status"), mode !== "signin" ? "Creating the account…" : "Signing in…");
  try {
    const session = await write(mode === "signin" ? "/login" : "/" + mode, payload);
    field("auth-password").value = "";
    field("auth-setup-code").value = "";
    accountChanged();
    const next = safeNext(new URLSearchParams(location.search).get("next"));
    if (next || session.user.role === "customer") { location.replace(accountDestination(session, next)); return; }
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

function accountDestination(session, next) {
  if (session.user.role === "customer" && (!next || next === "/intake" || next.startsWith("/review") && !next.includes("source=demo"))) return "/support";
  return next || "/account";
}

try {
  const session = await getSession();
  const next = safeNext(new URLSearchParams(location.search).get("next"));
  if (session.authenticated && next) location.replace(accountDestination(session, next));
  else display(session);
} catch {
  field("account-subtitle").textContent = "Workspace access";
  accessProblem("Reconnect to the local service to sign in or manage team access.");
}
