import { appRequest } from "./session.js";

function node(tag, className, text) {
  const result = document.createElement(tag);
  if (className) result.className = className;
  if (text !== undefined) result.textContent = text;
  return result;
}

function settlement(days) {
  if (days === 0) return "Same day";
  return days === 1 ? "1 day" : days + " days";
}

function scenarioResult(data) {
  const content = document.createDocumentFragment();
  const formatter = new Intl.NumberFormat(data.currency === "INR" ? "en-IN" : "en-US", {
    style: "currency", currency: data.currency, currencyDisplay: "code",
  });
  const money = (minor) => formatter.format(minor / 100);
  const options = [...data.options].sort((a, b) => a.fee_minor - b.fee_minor || a.settlement_days - b.settlement_days);
  const recommended = options.find((option) => option.name === data.recommended && option.eligible);
  const baseline = options.find((option) => option.name === data.baseline);

  const savings = node("div", "scenario-savings");
  if (recommended) {
    savings.append(node("span", "scenario-label", "Estimated fee savings"),
      node("strong", "scenario-saving-value", money(data.savings_minor)));
    let explanation = recommended.name + " costs " + money(recommended.fee_minor) + ".";
    if (baseline?.name === recommended.name) explanation += " This is also the fastest eligible option.";
    else if (baseline) explanation += " The fastest eligible option, " + baseline.name + ", costs " + money(baseline.fee_minor) + ".";
    savings.append(node("p", "scenario-comparison", explanation));
  } else {
    savings.append(node("strong", "scenario-no-match", "No eligible option"),
      node("p", "scenario-comparison", "Try a longer settlement deadline."));
  }
  content.append(savings);

  const list = node("ul", "scenario-options");
  list.setAttribute("aria-label", "Payment options, lowest fee first");
  for (const option of options) {
    const row = node("li", "scenario-option");
    row.dataset.eligible = String(option.eligible);
    const recommendedRow = option.name === recommended?.name;
    const name = node("div", "scenario-option-name");
    name.append(node("strong", "", option.name));
    if (recommendedRow) name.append(node("span", "scenario-tag", "Recommended"));
    row.append(name, node("span", "scenario-fee", money(option.fee_minor)));
    const terms = node("p", "scenario-terms", option.reason || "Settlement in " + settlement(option.settlement_days) + ".");
    if (!option.eligible) terms.classList.add("scenario-outside");
    row.append(terms);
    list.append(row);
  }
  content.append(list);
  return content;
}

export function mountScenario(parent, { invoiceId, source }) {
  const details = node("details", "payment-scenario");
  const summary = node("summary", "", "Compare payment options");
  const panel = node("div", "scenario-body");
  const help = node("p", "scenario-intro", "Compare simulated fees for settling this invoice within your deadline.");
  const deadline = node("select", "scenario-deadline");
  for (let days = 1; days <= 5; days++) {
    deadline.append(new Option(settlement(days), String(days), days === 3, days === 3));
  }
  const label = node("label", "scenario-controls");
  label.append(node("span", "", "Settlement deadline"), deadline);
  const notice = node("p", "scenario-notice");
  notice.setAttribute("role", "status");
  notice.setAttribute("aria-live", "polite");
  const results = node("div", "scenario-results");
  const retry = node("button", "scenario-retry", "Retry comparison");
  retry.type = "button";
  retry.hidden = true;
  panel.append(help, label, notice, results, retry);
  details.append(summary, panel);
  parent.append(details);

  let active = null;
  const cache = new Map();
  async function load() {
    active?.abort();
    if (!details.open || !details.isConnected) return;
    const days = deadline.value;
    retry.hidden = true;
    results.replaceChildren();
    if (cache.has(days)) {
      results.append(scenarioResult(cache.get(days)));
      results.setAttribute("aria-busy", "false");
      notice.classList.add("sr-only");
      notice.textContent = "Comparison ready for a " + days + "-day deadline.";
      return;
    }
    const request = new AbortController();
    active = request;
    const removal = new MutationObserver(() => {
      if (!details.isConnected) request.abort();
    });
    removal.observe(document.body, { childList: true, subtree: true });
    notice.classList.remove("sr-only");
    notice.textContent = "Comparing payment options…";
    results.setAttribute("aria-busy", "true");
    try {
      const params = new URLSearchParams({ source, max_days: days });
      const response = await appRequest("/api/v1/invoices/" + encodeURIComponent(invoiceId) + "/payment-scenario?" + params, {
        signal: request.signal,
      });
      if (!response.ok) throw new Error("Could not load comparison");
      const data = await response.json();
      if (!details.isConnected || !details.open || request.signal.aborted || active !== request) return;
      results.append(scenarioResult(data));
      cache.set(days, data);
      notice.classList.add("sr-only");
      notice.textContent = "Comparison ready for a " + days + "-day deadline.";
    } catch (error) {
      if (request.signal.aborted || !details.isConnected || !details.open) return;
      notice.textContent = "The fee comparison could not be loaded.";
      retry.hidden = false;
    } finally {
      removal.disconnect();
      if (active === request) {
        active = null;
        results.setAttribute("aria-busy", "false");
      }
    }
  }

  details.addEventListener("toggle", () => {
    if (details.open) load();
    else active?.abort();
  });
  deadline.addEventListener("change", load);
  retry.addEventListener("click", () => { deadline.focus(); load(); });
  return details;
}
