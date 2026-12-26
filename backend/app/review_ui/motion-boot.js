// Runs before first paint. A cross-page transition can be skipped when a page
// redirects itself during load; that is expected, so keep it out of the error log.
(() => {
  // Opening intro once per visit: the first page of a browser tab session only.
  // Moving between tabs/pages after that uses the quick page transition instead.
  let seen = false;
  try { seen = sessionStorage.getItem("nexus-intro-seen") === "1"; sessionStorage.setItem("nexus-intro-seen", "1"); }
  catch { seen = false; }
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!navigator.webdriver && !seen && !reduced) document.documentElement.classList.add("kx-intro");

  const quiet = (transition) => {
    if (!transition) return;
    for (const promise of [transition.ready, transition.finished, transition.updateCallbackDone]) promise?.catch(() => {});
  };
  window.addEventListener("pageswap", (event) => quiet(event.viewTransition));
  window.addEventListener("pagereveal", (event) => {
    quiet(event.viewTransition);
    try {
      const origin = JSON.parse(sessionStorage.getItem("nexus-vt-origin") || "null");
      sessionStorage.removeItem("nexus-vt-origin");
      if (origin && event.viewTransition) {
        document.documentElement.style.setProperty("--vt-x", origin.x + "%");
        document.documentElement.style.setProperty("--vt-y", origin.y + "%");
      }
    } catch { /* Open from the top. */ }
  });
})();
