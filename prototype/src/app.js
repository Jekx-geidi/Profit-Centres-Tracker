// @ts-check
/** Browser controller: routing, events, dialogs. All state changes go through store.js. */

import { SyntheticProvider } from "./data/provider.js";
import { esc, html } from "./html.js";
import { bindReviewCharts } from "./review-chart.js";
import { bindTrendCharts } from "./trend-chart.js";
import * as store from "./store.js";
import { renderDashboard } from "./views/dashboard.js";
import { renderExceptions } from "./views/exceptions.js";
import { renderMappings } from "./views/mappings.js";
import { DEFAULT_REGISTER, renderRegister } from "./views/register.js";
import { renderEvidence, renderReport } from "./views/report.js";
import { renderReview } from "./views/review.js";
import { ROUTES, renderShell } from "./views/shell.js";

const root = /** @type {HTMLElement} */ (document.getElementById("app"));
bindReviewCharts(root);
bindTrendCharts(root);
const dialog = /** @type {HTMLDialogElement} */ (document.getElementById("dialog"));
/** @type {import("./store.js").State} */
let state;
const ui = { route: "dashboard", navOpen: false, register: { ...DEFAULT_REGISTER }, tab: "unknown" };
const now = () => new Date().toISOString();

function page() {
  switch (ui.route) {
    case "register": return renderRegister(state, ui.register);
    case "review": return renderReview(state);
    case "exceptions": return renderExceptions(state, ui.tab);
    case "mappings": return renderMappings(state);
    case "report": return renderReport(state);
    default: return renderDashboard(state);
  }
}

/** Re-render, keeping focus on the equivalent control when it still exists. */
function render(focusSelector = "") {
  const active = /** @type {HTMLElement|null} */ (document.activeElement);
  const selector = focusSelector || (active && active !== document.body ? selectorFor(active) : "");
  root.innerHTML = renderShell(state, { ...ui, darkMode: document.documentElement.dataset.theme === "dark" }, page()).value;
  const target = selector ? /** @type {HTMLElement|null} */ (root.querySelector(selector)) : null;
  if (target) {
    target.focus();
    if (target instanceof HTMLInputElement && target.type === "search") target.setSelectionRange(target.value.length, target.value.length);
  }
}

/** @param {HTMLElement} el */
function selectorFor(el) {
  if (el.id) return `#${CSS.escape(el.id)}`;
  const name = el.getAttribute("name");
  if (name) return `[name="${CSS.escape(name)}"]`;
  const attrs = ["data-action", "data-line", "data-decision", "data-tab", "data-sort", "data-page", "data-op", "data-id"]
    .filter((a) => el.hasAttribute(a)).map((a) => `[${a}="${CSS.escape(el.getAttribute(a) ?? "")}"]`);
  return attrs.length ? attrs.join("") : "";
}

/** @param {string} message */
function announce(message) {
  const live = document.getElementById("live");
  if (live) { live.textContent = ""; setTimeout(() => { live.textContent = message; }, 30); }
}

/** @param {{state: any, error: string|null}} result @param {string} success */
function apply(result, success) {
  if (result.error) { announce(result.error); showMessage("Not done", result.error); return false; }
  state = result.state;
  render();
  if (success) announce(success);
  return true;
}

// --- dialogs ---

let returnFocus = "";
/** @param {string} title @param {import("./html.js").Safe} body @param {string} [submitLabel] @param {(form: FormData) => void} [onSubmit] */
function openDialog(title, body, submitLabel, onSubmit) {
  returnFocus = document.activeElement instanceof HTMLElement ? selectorFor(document.activeElement) : "";
  dialog.innerHTML = html`<form method="dialog" class="dialog-form">
    <header class="dialog-header"><h2 id="dialog-title">${title}</h2></header>
    <div class="dialog-body">${body}</div>
    <div class="actions">${submitLabel ? html`<button type="submit" value="ok">${submitLabel}</button>` : ""}
      <button type="submit" value="cancel" class="secondary" formnovalidate>${submitLabel ? "Cancel" : "Close"}</button></div>
  </form>`.value;
  const form = /** @type {HTMLFormElement} */ (dialog.querySelector("form"));
  form.addEventListener("submit", (event) => {
    const submitter = /** @type {HTMLButtonElement|null} */ (/** @type {SubmitEvent} */ (event).submitter);
    if (submitter?.value === "ok" && onSubmit) {
      if (!form.checkValidity()) { event.preventDefault(); form.reportValidity(); return; }
      onSubmit(new FormData(form));
    }
  });
  dialog.showModal();
  const first = /** @type {HTMLElement|null} */ (dialog.querySelector("textarea, input, select, button"));
  first?.focus();
}

dialog.addEventListener("close", () => {
  const target = returnFocus ? /** @type {HTMLElement|null} */ (root.querySelector(returnFocus)) : null;
  (target ?? /** @type {HTMLElement} */ (root.querySelector("main")))?.focus();
});

/** @param {string} title @param {string} message */
function showMessage(title, message) {
  openDialog(title, html`<p>${message}</p>`);
}

const DECISION_TEXT = {
  approved: ["Approve this cost? (demonstration)", "Approve", false],
  queried: ["Request clarification (demonstration)", "Send request", true],
  rejected: ["Reject this cost? (demonstration)", "Reject", true],
};

/** @param {string} lineId @param {string} decision */
function decide(lineId, decision) {
  const line = state.data.lines.find((l) => l.line_id === lineId);
  if (!line) return;
  const [title, label, needsNote] = DECISION_TEXT[decision];
  openDialog(title, html`<p><strong>${line.supplier}</strong>, ${line.currency} ${line.amount}, ${line.date}</p>
    <p class="note">Simulated: nothing is saved or sent. A decision means you recognise this cost; it is not payment approval.</p>
    <label>Note${needsNote ? " (required)" : " (optional)"}<textarea name="note" rows="3" ${needsNote ? html`required` : ""}></textarea></label>`,
  label, (form) => {
    apply(store.recordDecision(state, { lineId, decision, note: String(form.get("note") ?? ""), at: now() }),
      `${label}: ${line.supplier} (demonstration).`);
  });
}

/** @param {string} id @param {string} op */
function exceptionOp(id, op) {
  if (op === "resolve") {
    openDialog("Resolve this exception? (demonstration)", html`<p class="note">Resolving is final: a resolved exception cannot be reopened.</p>
      <label>How was it resolved? (required)<textarea name="note" rows="3" required></textarea></label>`, "Resolve", (form) => {
      apply(store.exceptionAction(state, { id, action: "resolve", note: String(form.get("note") ?? ""), at: now() }), "Exception resolved (demonstration).");
    });
    return;
  }
  const select = /** @type {HTMLSelectElement|null} */ (root.querySelector(`select[data-assignee="${CSS.escape(id)}"]`));
  apply(store.exceptionAction(state, { id, action: op, assignee: select?.value ?? "", at: now() }),
    op === "assign" ? "Exception assigned (demonstration)." : "Exception marked in review (demonstration).");
}

// --- events ---

root.addEventListener("click", (event) => {
  const el = /** @type {HTMLElement|null} */ ((/** @type {HTMLElement} */ (event.target)).closest("[data-action]"));
  if (!el || el.tagName === "SELECT") return;
  const a = el.dataset;
  switch (a.action) {
    case "toggle-nav": ui.navOpen = !ui.navOpen; render(); break;
    case "sort": ui.register = { ...ui.register, sort: a.sort ?? "date", dir: ui.register.sort === a.sort && ui.register.dir === "asc" ? "desc" : "asc", page: 1 }; render(); break;
    case "page": ui.register = { ...ui.register, page: Number(a.page) }; render(); break;
    case "clear-filters": ui.register = { ...DEFAULT_REGISTER }; render('[name="q"]'); break;
    case "evidence": openDialog("Evidence", renderEvidence(state, a.line ?? "")); break;
    case "decide": decide(a.line ?? "", a.decision ?? ""); break;
    case "exception": exceptionOp(a.id ?? "", a.op ?? ""); break;
    case "tab": ui.tab = a.tab ?? "unknown"; render(`#tab-${a.tab}`); break;
    case "tab-link": ui.tab = a.tab ?? "unknown"; break;
  }
});

root.addEventListener("keydown", (event) => {
  const el = /** @type {HTMLElement} */ (event.target);
  if (el.getAttribute("role") !== "tab" || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  const tabs = [...root.querySelectorAll('[role="tab"]')];
  const i = tabs.indexOf(el);
  const j = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : (i + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
  event.preventDefault();
  ui.tab = /** @type {HTMLElement} */ (tabs[j]).dataset.tab ?? ui.tab;
  render(`#tab-${ui.tab}`);
});

root.addEventListener("change", (event) => {
  const el = /** @type {HTMLSelectElement} */ (event.target);
  const action = el.dataset.action;
  if (action === "set-role") apply(store.setRole(state, el.value), `Demo role is now ${el.selectedOptions[0].text}.`);
  else if (action === "set-owner") apply(store.setOwner(state, el.value), `Acting as ${el.selectedOptions[0].text}.`);
  else if (action === "set-period") { ui.register = { ...ui.register, page: 1 }; apply(store.setPeriod(state, el.value), `Showing ${el.selectedOptions[0].text}.`); }
  else if (el.form?.dataset.form === "register" && el.tagName === "SELECT") { ui.register = { ...ui.register, [el.name]: el.value, page: 1 }; render(); }
});

let typing = 0;
root.addEventListener("input", (event) => {
  const el = /** @type {HTMLInputElement} */ (event.target);
  if (el.form?.dataset.form !== "register" || el.name !== "q") return;
  clearTimeout(typing);
  typing = window.setTimeout(() => { ui.register = { ...ui.register, q: el.value, page: 1 }; render('[name="q"]'); }, 200);
});

root.addEventListener("submit", (event) => {
  const form = /** @type {HTMLFormElement} */ (event.target);
  event.preventDefault();
  if (form.dataset.form === "propose") {
    const data = new FormData(form);
    apply(store.proposeMapping(state, { businessUnit: String(data.get("businessUnit")), centre: String(data.get("centre")).toUpperCase(),
      effectiveFrom: String(data.get("effectiveFrom")), at: now() }), "Mapping proposal added (demonstration).");
  }
});

/** @param {boolean} [navigated] true after a link was followed: focus moves to the page for screen readers */
function route(navigated = false) {
  const [name, query = ""] = location.hash.replace(/^#\//, "").split("?");
  ui.route = ROUTES.some(([r]) => r === name) ? name : "dashboard";
  ui.navOpen = false;
  // Demo deep links (#/review?role=cost_owner&owner=...): the same validated setters as the
  // switcher. A convenience for demonstrations, not a sign-in.
  if (state && query) {
    const params = new URLSearchParams(query);
    for (const [key, setter] of [["role", store.setRole], ["owner", store.setOwner], ["period", store.setPeriod]]) {
      const value = params.get(key);
      if (value) {
        const result = setter(state, value);
        if (!result.error) state = result.state;
      }
    }
    if (params.get("tab")) ui.tab = params.get("tab") ?? ui.tab;
  }
  if (state) {
    render();
    if (navigated) {  // never on first load: the demonstration banner must stay in view
      /** @type {HTMLElement|null} */ (root.querySelector("main"))?.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }
}
window.addEventListener("hashchange", () => route(true));

async function start() {
  root.innerHTML = `<div class="state-panel" role="status"><p>Loading synthetic demonstration data…</p></div>`;
  try {
    state = store.initialState(await new SyntheticProvider().load());
    route();
  } catch (error) {
    root.innerHTML = `<div class="state-panel error" role="alert"><h1>The prototype could not load its data</h1>
      <p>${esc(error instanceof Error ? error.message : String(error))}</p>
      <p>Serve the <code>prototype</code> folder over local HTTP (see docs/PHASE_1_6A.md); opening the file directly is blocked by the browser.</p>
      <button type="button" id="retry">Try again</button></div>`;
    document.getElementById("retry")?.addEventListener("click", () => location.reload());
  }
}

start();
