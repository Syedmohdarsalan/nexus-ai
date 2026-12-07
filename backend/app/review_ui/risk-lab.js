import { getSession, syncNavigation } from "./session.js";

const get = (id) => document.getElementById(id);
const count = (number) => number.toLocaleString("en-US");
const percent = (value) => value.toLocaleString("en-US", { style: "percent", maximumFractionDigits: 1 });
function el(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

function plot(results) {
  const test = results.splits.test;
  get("lab-total").textContent = count(test.rows);
  get("lab-anomalies").textContent = count(test.positives) + " labeled anomalies in this test period";
  for (const [key, title] of [["train","Training period"], ["validation","Validation period"], ["test","Test period"]]) {
    const pair = el("div");
    pair.append(el("dt",title), el("dd",count(results.splits[key].rows)));
    get("lab-splits").append(pair);
  }
  const methods = [results.methods.rules, results.methods.isolation_forest];
  const names = ["Invoice rules", "Isolation Forest"];
  for (const [field, title, definition] of [
    ["precision","Precision","Of the alerts raised, how many were labeled anomalies?"],
    ["recall","Recall","Of all labeled anomalies, how many did the method catch?"],
  ]) {
    const section = el("section", undefined, "lab-measure");
    section.append(el("h3",title), el("p",definition));
    methods.forEach((method, i) => {
      const row = el("div",undefined,"lab-line");
      const bar = el("progress");
      bar.max = 1;
      bar.value = method[field];
      bar.setAttribute("aria-label",names[i] + " " + title);
      const value = el("strong",percent(method[field]));
      row.append(bar,value);
      section.append(row);
    });
    get("lab-bars").append(section);
  }
  for (const [field,label] of [["tp","Anomalies flagged"],["fp","False alerts"],["fn","Missed anomalies"],["tn","Ordinary invoices passed"]]) {
    const row = el("tr");
    const header = el("th",label);
    header.scope = "row";
    row.append(header,...methods.map((method) => el("td",count(method[field]))));
    get("lab-counts").append(row);
  }
}
async function load() {
  try {
    const response = await fetch("/api/v1/evaluation", {cache:"no-store"});
    if (!response.ok) throw new Error();
    plot(await response.json());
    get("lab-results").hidden = false;
    get("lab-status").hidden = true;
  } catch {
    get("lab-status").textContent = "The evaluation could not be loaded. Refresh the page to try again.";
  }
}
getSession().then((session) => syncNavigation(session,"/risk-lab")).catch(() => {});
load();
