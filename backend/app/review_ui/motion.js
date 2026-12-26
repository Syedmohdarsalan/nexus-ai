// NEXUS AI motion helpers: number count-ups, pointer light, loading shimmer,
// scroll reveals and a page-arrival bar. Pure decoration; the pages work without it.
const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
const still = () => reduced.matches;

// Count numbers up from their previous value when the app writes a new one.
const counters = new WeakMap();
const numberPattern = /^-?[\d,]+(\.\d+)?%?$/;

function formatLike(sample, value) {
  const decimals = (sample.split(".")[1] || "").replace("%", "").length;
  const text = value.toLocaleString("en-US", {
    minimumFractionDigits: decimals, maximumFractionDigits: decimals, useGrouping: sample.includes(","),
  });
  return sample.endsWith("%") ? text + "%" : text;
}

function countUp(node) {
  const text = node.textContent.trim();
  const state = counters.get(node) || { shown: null, frame: 0 };
  counters.set(node, state);
  if (text === state.shown) return;
  cancelAnimationFrame(state.frame);
  if (!numberPattern.test(text) || still()) { state.shown = text; return; }
  const target = Number(text.replace(/[,%]/g, ""));
  const start = state.shown && numberPattern.test(state.shown) ? Number(state.shown.replace(/[,%]/g, "")) : 0;
  if (start === target) { state.shown = text; return; }
  const began = performance.now();
  const duration = Math.min(1100, 450 + Math.log10(Math.abs(target - start) + 1) * 220);
  const step = (now) => {
    const progress = Math.min(1, (now - began) / duration);
    const eased = 1 - Math.pow(1 - progress, 4);
    state.shown = progress === 1 ? text : formatLike(text, start + (target - start) * eased);
    node.textContent = state.shown;
    if (progress < 1) state.frame = requestAnimationFrame(step);
    else { node.classList.remove("count-pop"); void node.offsetWidth; node.classList.add("count-pop"); }
  };
  state.frame = requestAnimationFrame(step);
}

const countSelector = ".metric strong, .report-counts strong, .lab-panel strong, #member-count, .history-count";
const loadingSelector = ".queue-state strong, .detail-empty, .members-status, .workflow-hint, #page-info, .form-status, .intake-status, .support-empty, .engine-status, #history-status, .answer-body > p:only-child";

function refresh(root = document) {
  for (const node of root.querySelectorAll(countSelector)) countUp(node);
  for (const node of root.querySelectorAll(loadingSelector)) {
    node.classList.toggle("is-loading", !still() && /…$/.test(node.textContent.trim()));
  }
}

let scheduled = false;
const observer = new MutationObserver(() => {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => { scheduled = false; refresh(); watchReveals(); });
});

// Light that follows the pointer across cards.
document.addEventListener("pointermove", (event) => {
  const card = event.target.closest?.(".metric, .lab-panel, .auth-card");
  if (!card) return;
  const box = card.getBoundingClientRect();
  card.style.setProperty("--mx", event.clientX - box.left + "px");
  card.style.setProperty("--my", event.clientY - box.top + "px");
}, { passive: true });

// Panels further down the page rise into view as they are reached.
const revealer = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    entry.target.classList.remove("reveal-pending");
    entry.target.classList.add("reveal-in");
    revealer.unobserve(entry.target);
  }
}, { rootMargin: "0px 0px -8% 0px" }) : null;

function watchReveals() {
  if (!revealer || still()) return;
  for (const panel of document.querySelectorAll(".lab-panel:not([data-reveal]), .workspace-footer:not([data-reveal])")) {
    panel.dataset.reveal = "";
    if (panel.getBoundingClientRect().top > window.innerHeight) {
      panel.classList.add("reveal-pending");
      revealer.observe(panel);
    }
  }
}

// A slim bar shows that the next page is on its way.
const bar = document.createElement("div");
bar.className = "motion-bar";
bar.setAttribute("aria-hidden", "true");
document.addEventListener("click", (event) => {
  const link = event.target.closest?.("a[href]");
  if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || link.target) return;
  const url = new URL(link.href, location.href);
  if (url.origin !== location.origin || (url.pathname === location.pathname && url.search === location.search)) return;
  if (url.pathname.startsWith("/api/") || url.pathname.endsWith(".csv")) return;
  bar.classList.remove("is-active");
  void bar.offsetWidth;
  bar.classList.add("is-active");
});
window.addEventListener("pageshow", () => bar.classList.remove("is-active"));

function start() {
  document.body.append(bar);
  refresh();
  watchReveals();
  observer.observe(document.body, { subtree: true, childList: true, characterData: true });
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
else start();

// ───────────── Expressive layer ─────────────
const finePointer = window.matchMedia("(pointer: fine)");

function addScenery() {
  const backdrop = document.createElement("div");
  backdrop.className = "kx-backdrop";
  backdrop.setAttribute("aria-hidden", "true");
  backdrop.append(document.createElement("i"), document.createElement("i"));
  const grain = document.createElement("div");
  grain.className = "kx-grain";
  grain.setAttribute("aria-hidden", "true");
  const meter = document.createElement("div");
  meter.className = "kx-scroll";
  meter.setAttribute("aria-hidden", "true");
  document.body.prepend(backdrop);
  document.body.append(grain, meter);

  const update = () => {
    const room = document.documentElement.scrollHeight - innerHeight;
    meter.style.transform = `scaleX(${room > 0 ? Math.min(1, scrollY / room) : 0})`;
  };
  addEventListener("scroll", update, { passive: true });
  addEventListener("resize", update, { passive: true });
  update();
}

// Split page titles into letters that flip into place, with an outlined echo behind.
function kineticTitles() {
  for (const title of document.querySelectorAll(".page-heading h1")) {
    const text = title.textContent;
    if (title.querySelector(".kx-word") || !text.trim()) continue;
    title.dataset.echo = text.trim();
    if (still()) continue;
    let index = 0;
    const parts = [];
    text.split(/(\s+)/).forEach((piece) => {
      if (!piece) return;
      if (/^\s+$/.test(piece)) { parts.push(document.createTextNode(piece)); return; }
      const word = document.createElement("span");
      word.className = "kx-word";
      for (const letter of piece) {
        const char = document.createElement("span");
        char.className = "kx-char";
        char.style.setProperty("--i", index++);
        char.textContent = letter;
        word.append(char);
      }
      parts.push(word);
    });
    title.setAttribute("aria-label", text.trim());
    title.replaceChildren(...parts);
  }
}

// Section headings decode themselves the first time they appear.
const glyphs = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789#%&*+";
function scramble(node) {
  const finalText = node.textContent;
  if (!finalText.trim() || finalText.length > 48 || still()) return;
  let frame = 0;
  let last = finalText;
  const total = 18;
  const tick = () => {
    if (node.textContent !== last) return; // The app changed the text: leave it alone.
    frame += 1;
    const solved = Math.floor((frame / total) * finalText.length);
    last = frame >= total ? finalText : Array.from(finalText, (ch, i) =>
      i < solved || ch === " " ? ch : glyphs[(Math.random() * glyphs.length) | 0]).join("");
    node.textContent = last;
    if (frame < total) setTimeout(() => requestAnimationFrame(tick), 28);
  };
  tick();
}
const decoder = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (!entry.isIntersecting) continue;
    decoder.unobserve(entry.target);
    setTimeout(() => scramble(entry.target), 250);
  }
}, { threshold: 0.6 }) : null;
function watchHeadings() {
  if (!decoder) return;
  for (const heading of document.querySelectorAll(".panel h2:not([data-decoded]), .lab-panel h2:not([data-decoded]), .access-guide h2:not([data-decoded])")) {
    heading.dataset.decoded = "";
    if (heading.closest("[hidden]")) continue;
    decoder.observe(heading);
  }
}

// Cards tilt toward the pointer; key buttons lean toward it.
function tilt(event) {
  const card = event.target.closest?.(".metric, .lab-panel, .auth-card");
  if (!card || still() || !finePointer.matches) return;
  const box = card.getBoundingClientRect();
  const x = (event.clientX - box.left) / box.width - 0.5;
  const y = (event.clientY - box.top) / box.height - 0.5;
  const strength = card.classList.contains("metric") ? 9 : 3;
  card.classList.add("is-tilting");
  card.style.setProperty("--ry", (x * strength).toFixed(2) + "deg");
  card.style.setProperty("--rx", (-y * strength).toFixed(2) + "deg");
}
function untilt(event) {
  const card = event.target.closest?.(".metric, .lab-panel, .auth-card");
  if (!card || (event.relatedTarget && card.contains(event.relatedTarget))) return;
  card.classList.remove("is-tilting");
  card.style.removeProperty("--rx");
  card.style.removeProperty("--ry");
}
const magnetic = ".primary-button, .account-link, .state-action, .lab-download, .secondary-button";
function pull(event) {
  const button = event.target.closest?.(magnetic);
  if (!button || still() || !finePointer.matches || button.disabled) return;
  const box = button.getBoundingClientRect();
  const dx = event.clientX - (box.left + box.width / 2);
  const dy = event.clientY - (box.top + box.height / 2);
  button.classList.add("kx-magnet");
  button.style.translate = `${(dx * 0.18).toFixed(1)}px ${(dy * 0.3).toFixed(1)}px`;
}
function release(event) {
  const button = event.target.closest?.(magnetic);
  if (!button || (event.relatedTarget && button.contains(event.relatedTarget))) return;
  button.style.translate = "";
}

// A soft ring trails the pointer and grows over anything clickable.
function companion() {
  if (!finePointer.matches || still()) return;
  const ring = document.createElement("div");
  ring.className = "kx-cursor";
  ring.setAttribute("aria-hidden", "true");
  document.body.append(ring);
  let x = -100, y = -100, rx = x, ry = y, running = false;
  const follow = () => {
    rx += (x - rx) * 0.2;
    ry += (y - ry) * 0.2;
    ring.style.transform = `translate3d(${rx}px, ${ry}px, 0)`;
    running = Math.abs(x - rx) + Math.abs(y - ry) > 0.3;
    if (running) requestAnimationFrame(follow);
  };
  addEventListener("pointermove", (event) => {
    if (event.pointerType !== "mouse") return;
    x = event.clientX; y = event.clientY;
    ring.classList.add("is-visible");
    ring.classList.toggle("is-hot", Boolean(event.target.closest?.("a, button, summary, select, label, input, textarea")));
    if (!running) { running = true; requestAnimationFrame(follow); }
  }, { passive: true });
  document.documentElement.addEventListener("pointerleave", () => ring.classList.remove("is-visible"));
  addEventListener("pointerdown", (event) => {
    ring.classList.add("is-down");
    if (event.pointerType !== "mouse") return;
    const burst = document.createElement("span");
    burst.className = "kx-burst";
    burst.style.left = event.clientX + "px";
    burst.style.top = event.clientY + "px";
    document.body.append(burst);
    setTimeout(() => burst.remove(), 700);
  });
  addEventListener("pointerup", () => ring.classList.remove("is-down"));
}

// Remember where a link was clicked so the next page opens from that point.
document.addEventListener("click", (event) => {
  const link = event.target.closest?.("a[href]");
  if (!link) return;
  try {
    sessionStorage.setItem("nexus-vt-origin", JSON.stringify({ x: event.clientX / innerWidth * 100, y: event.clientY / innerHeight * 100 }));
  } catch { /* Transitions then open from the top. */ }
});

// Opening intro: logo bars rise, the name flips in letter by letter, then the curtain lifts.
function intro() {
  const root = document.documentElement;
  if (!root.classList.contains("kx-intro")) return;
  const layer = document.createElement("div");
  layer.className = "kx-intro-layer";
  layer.setAttribute("aria-hidden", "true");
  const mark = Object.assign(document.createElement("span"), { className: "kx-intro-mark" });
  for (let bar = 0; bar < 3; bar += 1) mark.append(document.createElement("i"));
  const name = Object.assign(document.createElement("div"), { className: "kx-intro-name" });
  [..."NEXUS AI"].forEach((letter, index) => {
    const char = Object.assign(document.createElement("span"), { textContent: letter === " " ? "\u00a0" : letter });
    char.style.setProperty("--i", index);
    name.append(char);
  });
  const line = Object.assign(document.createElement("div"), { className: "kx-intro-line" });
  const tag = Object.assign(document.createElement("p"), { className: "kx-intro-tag", textContent: "Invoice review that shows its work" });
  const stage = Object.assign(document.createElement("div"), { className: "kx-intro-stage" });
  stage.append(mark, name, line, tag);
  layer.append(stage);
  document.body.append(layer);

  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    layer.classList.add("is-leaving");
    root.classList.remove("kx-intro");
    setTimeout(() => layer.remove(), 900);
  };
  layer.addEventListener("click", finish);
  addEventListener("keydown", finish, { once: true });
  setTimeout(finish, 2600);
}

function expressive() {
  intro();
  addScenery();
  kineticTitles();
  watchHeadings();
  companion();
  document.addEventListener("pointermove", (event) => { tilt(event); pull(event); }, { passive: true });
  document.addEventListener("pointerout", (event) => { untilt(event); release(event); });
  new MutationObserver(() => requestAnimationFrame(() => { kineticTitles(); watchHeadings(); }))
    .observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["hidden"] });
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", expressive, { once: true });
else expressive();
