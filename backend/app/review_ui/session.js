const authPath = "/api/v1/auth";
let knownSession = null;
let checking = false;
const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("nexus-account") : null;
const sessionKey = "nexus-account-change";

export function safeNext(value) {
  if (!value || !value.startsWith("/") || value.startsWith("//")) return null;
  let url;
  try { url = new URL(value, location.origin); } catch { return null; }
  if (url.origin !== location.origin || !["/review", "/intake", "/support", "/assistant", "/risk-lab"].includes(url.pathname)) return null;
  return url.pathname + url.search;
}

export function accountUrl(next = location.pathname + location.search) {
  const safe = safeNext(next);
  return safe ? "/account?" + new URLSearchParams({ next: safe }) : "/account";
}

export function signIn(next) {
  document.documentElement.classList.add("session-suspended");
  location.replace(accountUrl(next));
}
export function mayWrite(user) { return user?.role === "admin" || user?.role === "reviewer"; }

export function appRequest(url, options = {}) {
  const headers = new Headers(options.headers);
  if (options.method && !["GET", "HEAD"].includes(options.method.toUpperCase())) headers.set("X-Nexus-Request", "1");
  return fetch(url, { cache: "no-store", ...options, headers }).then((response) => {
    if (response.status === 401 && url !== authPath + "/login" && url !== authPath + "/session") {
      if (location.pathname === "/account") reloadAccount();
      else {
        window.dispatchEvent(new Event("nexus-signout"));
        signIn(location.pathname + location.search);
      }
    }
    return response;
  });
}

export async function getSession() {
  const response = await appRequest(authPath + "/session");
  if (!response.ok) throw new Error("Account access is temporarily unavailable.");
  knownSession = await response.json();
  return knownSession;
}

export function accountChanged() {
  window.dispatchEvent(new Event("nexus-signout"));
  if (channel) channel.postMessage("changed");
  else try { localStorage.setItem(sessionKey, String(Date.now())); } catch { /* Session is also checked on focus. */ }
}

function reloadAccount() {
  document.documentElement.classList.add("session-suspended");
  window.dispatchEvent(new Event("nexus-signout"));
  location.reload();
}

channel?.addEventListener("message", reloadAccount);
window.addEventListener("storage", (event) => { if (event.key === sessionKey) reloadAccount(); });
window.addEventListener("pageshow", (event) => { if (event.persisted) reloadAccount(); });
window.addEventListener("pagehide", (event) => {
  if (event.persisted) document.documentElement.classList.add("session-suspended");
});
document.addEventListener("visibilitychange", async () => {
  if (checking || !knownSession || document.visibilityState !== "visible") return;
  checking = true;
  try {
    const previous = knownSession;
    const latest = await getSession();
    if (previous.user?.id !== latest.user?.id || previous.user?.role !== latest.user?.role
        || previous.setup_required !== latest.setup_required) reloadAccount();
  } catch { /* API requests still enforce the session when the service is available. */ }
  finally { checking = false; }
});

export function syncNavigation(session, next) {
  if (session.user?.role === "customer") {
    for (const link of document.querySelectorAll('.workspace-nav a[href="/intake"]')) link.hidden = true;
    for (const link of document.querySelectorAll('.workspace-nav a[href="/review"]')) link.href = "/review?source=demo";
  }
  const account = document.getElementById("nav-account");
  if (!account) return;
  const label = session.authenticated ? "Account" : session.setup_required ? "Set up account" : "Sign in";
  account.textContent = label;
  account.href = session.authenticated ? "/account" : accountUrl(next);
  if (session.authenticated) account.title = session.user.username + " · " + session.user.role;
}

export function accessProblem(message) {
  const panel = document.getElementById("access-panel");
  panel.hidden = false;
  panel.querySelector("h2").textContent = "Account service unavailable";
  panel.querySelector("p").textContent = message;
  const link = panel.querySelector("a");
  link.textContent = "Try again";
  link.href = location.pathname + location.search;
}
