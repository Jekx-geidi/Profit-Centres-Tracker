// @ts-check
/** Browser controller: routing, events, dialogs. All state changes go through store.js. */

import { SyntheticProvider } from "./data/provider.js";
import { esc, html } from "./html.js";
import { bindReviewCharts } from "./review-chart.js";
import { bindTrendCharts } from "./trend-chart.js";
import * as store from "./store.js";
import { renderDashboard } from "./views/dashboard.js";
import { setupDashboardLayout } from "./dashboard-layout.js";
import { renderExceptions } from "./views/exceptions.js";
import { renderMappings } from "./views/mappings.js";
import { DEFAULT_REGISTER, renderRegister } from "./views/register.js";
import { renderEvidence, renderReport } from "./views/report.js";
import { buildReportDownload } from "./report-download.js";
import { renderReview } from "./views/review.js";
import { ROUTES, renderShell } from "./views/shell.js";
import { notificationsFor } from "./notifications.js";
import { personaForEmail, signIn } from "./signin.js";
import { saveDemoSession, restoreDemoSession } from "./demo-session.js";
import { renderSignIn } from "./views/signin.js";

const root = /** @type {HTMLElement} */ (document.getElementById("app"));
bindReviewCharts(root);
bindTrendCharts(root);
const dialog = /** @type {HTMLDialogElement} */ (document.getElementById("dialog"));
/** @type {import("./store.js").State} */
let state;
// navCollapsed: desktop sidebar shows icons only. Kept for this tab only, like the rest of the UI state.
// Notifications: which ids this tab has shown (badge) and which were new when the panel opened.
// Demo sign-in (signin.js): not authentication. Signing out discards the session's simulated actions.
const ui = { route: "dashboard", navOpen: false, navCollapsed: false, register: { ...DEFAULT_REGISTER }, tab: "unknown",
  notificationsOpen: false, seenNotifications: new Set(), newNotifications: new Set(), accountOpen: false,
  signedIn: false, signedOut: false, signinError: /** @type {string|null} */ (null), signinEmail: "",
  // The sign-in page is the sole public route; app routes require a fresh demo session.
  page: /** @type {"signin"|null} */ (null) };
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
  if (!ui.signedIn) {
    root.innerHTML = renderSignIn(state.data, { error: ui.signinError, email: ui.signinEmail, signedOut: ui.signedOut }).value;
    /** @type {HTMLElement|null} */ (root.querySelector(focusSelector || "#main"))?.focus({ preventScroll: true });
    return;
  }
  root.innerHTML = renderShell(state, { ...ui, darkMode: document.documentElement.dataset.theme === "dark" }, page()).value;
  setupDashboardLayout(root);
  syncTopHeight();
  const target = selector ? /** @type {HTMLElement|null} */ (root.querySelector(selector)) : null;
  if (target) {
    target.focus();
    if (target instanceof HTMLInputElement && target.type === "search") target.setSelectionRange(target.value.length, target.value.length);
  }
}

/** Per-session UI state; the route stays, so a deep link survives sign-in. */
function resetSession() {
  Object.assign(ui, { navOpen: false, register: { ...DEFAULT_REGISTER }, tab: "unknown", notificationsOpen: false, accountOpen: false,
    seenNotifications: new Set(), newNotifications: new Set(), signedOut: false, signinError: null, signinEmail: "" });
}

/** Back to the sign-in page with a fresh state: every simulated action of the session is discarded. */
function signOut() {
  try { saveDemoSession(window.sessionStorage, null); } catch { /* Storage can be disabled. */ }
  state = store.initialState(state.data);
  resetSession();
  Object.assign(ui, { signedIn: false, signedOut: true });
  location.hash = "#/signin";  // the hashchange renders the sign-in page
}

/** Start a fresh session as a demo persona, then open the page that was asked for (default: dashboard). */
function finishSignIn(value) {
  const result = signIn(state.data, value);
  if (!result.state) { ui.signinError = result.error; render("#signin-email"); return; }
  state = result.state;
  resetSession();
  ui.signedIn = true;
  try { saveDemoSession(window.sessionStorage, state); } catch { /* Storage can be disabled. */ }
  if (ui.page) location.hash = `#/${ui.route}`;
  else route(true);
  announce(`Signed in as ${state.data.people[store.actor(state) ?? ""] ?? store.actor(state)} (demonstration).`);
}

/** The sticky sidebar sits under the sticky header, whose height changes as it wraps. */
function syncTopHeight() {
  const top = root.querySelector(".top");
  if (top) document.documentElement.style.setProperty("--top-height", `${top.getBoundingClientRect().height}px`);
}
window.addEventListener("resize", syncTopHeight);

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
  // A click outside the panel closes it; an action, if any, renders next, otherwise render here without moving focus.
  if (ui.notificationsOpen && !(/** @type {HTMLElement} */ (event.target)).closest(".notify")) closeNotifications(!el, false);
  if (ui.accountOpen && !(/** @type {HTMLElement} */ (event.target)).closest(".side-footer")) { ui.accountOpen = false; if (!el) render(""); }
  if (!el || el.tagName === "SELECT") return;
  const a = el.dataset;
  switch (a.action) {
    case "toggle-nav": ui.navOpen = !ui.navOpen; render(); break;
    case "download-report": {
      const report = buildReportDownload(state, a.format ?? 'html');
      const url = URL.createObjectURL(new Blob([report.content], { type: report.type }));
      const link = document.createElement('a');
      link.href = url;
      link.download = report.filename;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      announce('Report downloaded.');
      break;
    }
    case "toggle-password": togglePassword(el); break;
    case "sign-out": signOut(); break;
    case "toggle-account": ui.accountOpen = !ui.accountOpen; render(ui.accountOpen ? '#account-panel [data-action="toggle-theme"]' : '[data-action="toggle-account"]'); break;
    case "sign-in-as": finishSignIn(a.persona ?? ""); break;
    case "show-how": {
      const how = /** @type {HTMLElement|null} */ (root.querySelector("#how"));
      how?.scrollIntoView({ behavior: "smooth", block: "start" });
      how?.focus({ preventScroll: true });
      break;
    }
    case "toggle-notifications": ui.notificationsOpen ? closeNotifications(true) : openNotifications(); break;
    case "open-notification": closeNotifications(false); if (el.getAttribute("href") === location.hash) render(); break;
    case "toggle-collapse": ui.navCollapsed = !ui.navCollapsed; render('[data-action="toggle-collapse"]'); break;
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

/** @param {HTMLElement} button */
function togglePassword(button) {
  const input = /** @type {HTMLInputElement|null} */ (root.querySelector("#signin-password"));
  if (!input) return;
  const visible = input.type === "password";
  input.type = visible ? "text" : "password";
  button.setAttribute("aria-pressed", String(visible));
  button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
  button.setAttribute("title", visible ? "Hide password" : "Show password");
  input.focus();
}

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && ui.notificationsOpen) closeNotifications(true);
  if (event.key === "Escape" && ui.accountOpen) { ui.accountOpen = false; render('[data-action="toggle-account"]'); }
});

function openNotifications() {
  const ids = notificationsFor(state).map((n) => n.id);
  ui.newNotifications = new Set(ids.filter((id) => !ui.seenNotifications.has(id)));
  ids.forEach((id) => ui.seenNotifications.add(id));
  ui.notificationsOpen = true;
  render('[data-action="toggle-notifications"]');
}

/**
 * @param {boolean} rerender re-render now (false when a navigation or another action renders next)
 * @param {boolean} [focusBell] return focus to the bell, as after Escape or the bell itself
 */
function closeNotifications(rerender, focusBell = true) {
  ui.notificationsOpen = false;
  ui.newNotifications = new Set();
  if (rerender) render(focusBell ? '[data-action="toggle-notifications"]' : "");
}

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
  if (action === "set-role") apply(store.setRole(state, el.value), `Impersonating ${el.selectedOptions[0].text} (demonstration).`);
  else if (action === "set-owner") apply(store.setOwner(state, el.value), `Impersonating ${el.selectedOptions[0].text} (demonstration).`);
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
  if (form.dataset.form === "signin") {
    ui.signinEmail = String(new FormData(form).get("email") ?? "");
    const found = personaForEmail(state.data, ui.signinEmail, String(new FormData(form).get("password") ?? ""));
    if (!found.value) { ui.signinError = found.error; render("#signin-email"); return; }
    finishSignIn(found.value);
    return;
  }
  if (form.dataset.form === "propose") {
    const data = new FormData(form);
    apply(store.proposeMapping(state, { businessUnit: String(data.get("businessUnit")), centre: String(data.get("centre")).toUpperCase(),
      effectiveFrom: String(data.get("effectiveFrom")), at: now() }), "Mapping proposal added (demonstration).");
  }
});

/** @param {boolean} [navigated] true after a link was followed: focus moves to the page for screen readers */
function route(navigated = false) {
  const [name, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const publicPage = name === "" || name === "home" || name === "signin" ? "signin" : null;
  if (publicPage && ui.signedIn) { location.replace("#/dashboard"); return; }  // signed in: straight to the app
  ui.page = publicPage;
  if (!publicPage) ui.route = ROUTES.some(([r]) => r === name) ? name : "dashboard";
  ui.navOpen = false;
  ui.notificationsOpen = false;
  ui.accountOpen = false;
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
  root.innerHTML = `<div class="state-panel loading-panel" role="status"><svg class="morphing-infinity" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M 12 8 C 14.21 8 16 9.79 16 12 C 16 14.21 14.21 16 12 16 C 9.79 16 8 14.21 8 12 C 8 9.79 9.79 8 12 8 Z"><animate attributeName="d" dur="5s" repeatCount="indefinite" calcMode="spline" keyTimes="0;0.25;0.5;0.75;1" keySplines="0.42 0 0.58 1;0.42 0 0.58 1;0.42 0 0.58 1;0.42 0 0.58 1" values="M 12 8 C 14.21 8 16 9.79 16 12 C 16 14.21 14.21 16 12 16 C 9.79 16 8 14.21 8 12 C 8 9.79 9.79 8 12 8 Z;M 12 12 C 14 8.5 19 8.5 19 12 C 19 15.5 14 15.5 12 12 C 10 8.5 5 8.5 5 12 C 5 15.5 10 15.5 12 12 Z;M 12 16 C 14.21 16 16 14.21 16 12 C 16 9.79 14.21 8 12 8 C 9.79 8 8 9.79 8 12 C 8 14.21 9.79 16 12 16 Z;M 12 12 C 14 8.5 19 8.5 19 12 C 19 15.5 14 15.5 12 12 C 10 8.5 5 8.5 5 12 C 5 15.5 10 15.5 12 12 Z;M 12 8 C 14.21 8 16 9.79 16 12 C 16 14.21 14.21 16 12 16 C 9.79 16 8 14.21 8 12 C 8 9.79 9.79 8 12 8 Z"/></path></svg><p>Loading synthetic demonstration data…</p></div>`;
  try {
    state = store.initialState(await new SyntheticProvider().load());
    try {
      const restored = restoreDemoSession(window.sessionStorage, state.data);
      if (restored) { state = restored; ui.signedIn = true; }
    } catch { /* Storage can be disabled. */ }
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
