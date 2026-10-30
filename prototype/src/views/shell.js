// @ts-check
import { html } from "../html.js";
import { ROLES } from "../roles.js";
import { actor } from "../store.js";
import { person } from "./ui.js";
import { icon } from "./icons.js";
import { attentionFor, activityFor } from "../notifications.js";

const ROUTE_ICONS = { dashboard: "widget-2", register: "bill-list", review: "checklist", exceptions: "danger-triangle", mappings: "buildings-2", report: "chart-square" };

export const ROUTES = [
  ["dashboard", "Dashboard"],
  ["register", "Expense register"],
  ["review", "Cost-owner review"],
  ["exceptions", "Exceptions"],
  ["mappings", "Business Units"],
  ["report", "Reports"],
];

/** @param {string} period */
export function periodLabel(period) {
  const [y, m] = period.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleString("en-AU", { month: "long", year: "numeric", timeZone: "UTC" });
}

/** Avatar letters: "Sam Chen (demo)" → "SC". @param {string} name */
export function initials(name) {
  const words = name.replace(/\(.*?\)/g, "").trim().split(/\s+/).filter((w) => /^\p{L}/u.test(w));
  return words.length ? (words[0][0] + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase() : "?";
}

/**
 * @param {import("../store.js").State} state
 * @param {{route: string, navOpen: boolean, navCollapsed?: boolean, darkMode?: boolean, accountOpen?: boolean,
 *   notificationsOpen?: boolean, seenNotifications?: Set<string>, newNotifications?: Set<string>}} ui
 * @param {any} content Safe HTML for the page
 */
export function renderShell(state, ui, content) {
  const title = (ROUTES.find(([r]) => r === ui.route) ?? ROUTES[0])[1];
  const firstName = state.data.people[actor(state) ?? ""]?.replace(/\(demo\)/gi, "").trim().split(/\s+/)[0] || "there";
  const owners = [...new Set(state.data.lines.map((l) => l.owner).filter(Boolean))].sort();
  const name = person(state.data.people, actor(state) ?? "");
  return html`
<a class="skip" href="#main">Skip to content</a>
<div class="banner" role="note"><strong>Demonstration only.</strong> Synthetic data. Actions are simulated in this tab and
  never saved or sent. The demo sign-in and the role switcher are not security.</div>
<header class="top" data-nav-open="${ui.navOpen ? "true" : "false"}">
  <div class="brand"><button type="button" class="menu-toggle" data-action="toggle-nav" aria-expanded="${ui.navOpen ? "true" : "false"}"
    aria-controls="main-nav" aria-label="Toggle navigation" title="${ui.navOpen ? "Close navigation" : "Open navigation"}">${icon("hamburger-menu")}</button><img class="logo logo-light" src="assets/profit-centres-logo-light.png" alt="Geidi Profit Centres" width="1372" height="474"><img class="logo logo-dark" src="assets/profit-centres-logo.png" alt="Geidi Profit Centres" width="1916" height="661"></div>
  <div class="header-actions">
  <form class="controls" data-form="context" aria-label="Demonstration context">
    <label>Impersonate role (demo)
      <select name="role" data-action="set-role">${Object.entries(ROLES).map(([key, r]) =>
        html`<option value="${key}" ${state.role === key ? html`selected` : ""}>${r.label}</option>`)}</select></label>
    ${state.role === "cost_owner" ? html`<label>Impersonate cost owner
      <select name="owner" data-action="set-owner">${owners.map((o) =>
        html`<option value="${o}" ${state.owner === o ? html`selected` : ""}>${person(state.data.people, o)}</option>`)}</select></label>` : ""}
    <label>Reporting period
      <select name="period" data-action="set-period">${state.data.meta.periods.map((p) =>
        html`<option value="${p}" ${state.period === p ? html`selected` : ""}>${periodLabel(p)}</option>`)}</select></label>
  </form>
  ${renderNotifications(state, ui)}
  </div>
</header>
<div class="layout${ui.navCollapsed ? " nav-collapsed" : ""}">
  <nav class="side" aria-label="Main"><div class="side-inner">
    <button type="button" class="collapse-toggle" data-action="toggle-collapse" aria-expanded="${ui.navCollapsed ? "false" : "true"}"
      aria-controls="main-nav" title="${ui.navCollapsed ? "Expand sidebar" : "Collapse sidebar"}">${icon("hamburger-menu")}<span class="nav-label">${ui.navCollapsed ? "Expand sidebar" : "Collapse sidebar"}</span></button>
    <ul id="main-nav" class="${ui.navOpen ? "open" : ""}">${ROUTES.map(([route, label]) => html`<li><a href="#/${route}"
      ${ui.route === route ? html`aria-current="page"` : ""}${ui.navCollapsed ? html` title="${label}"` : ""}>${icon(ROUTE_ICONS[route])}<span class="nav-label">${label}</span></a></li>`)}</ul>
    <div class="side-footer">
      <button type="button" class="account" data-action="toggle-account" aria-expanded="${ui.accountOpen ? "true" : "false"}"
        aria-controls="account-panel" title="${name}"><span class="avatar" aria-hidden="true">${initials(name)}</span><span class="account-text nav-label">
        <span class="account-name">${name}</span><span class="account-role">${ROLES[state.role].label} · demo sign-in</span></span></button>
      <div id="account-panel" class="account-panel" ${ui.accountOpen ? "" : html`hidden`}>
        <button type="button" class="theme-toggle" data-action="toggle-theme" aria-label="Dark mode" aria-pressed="${ui.darkMode ? "true" : "false"}" title="Switch to ${ui.darkMode ? "light" : "dark"} mode"><span class="theme-moon">${icon("moon")}</span><span class="theme-sun">${icon("sun-2")}</span><span>Dark mode</span></button>
        <button type="button" class="sign-out" data-action="sign-out" title="Sign out">${icon("logout-2")}<span>Sign out</span></button>
      </div>
    </div>
  </div></nav>
  <main id="main" tabindex="-1">
    <div class="page-head">${ui.route === "dashboard" ? html`<p class="page-eyebrow">${title}</p><h1>Welcome back, ${firstName}.</h1>` : html`<h1>${title}</h1>`}<p class="sub">${periodLabel(state.period)} · viewing as
      ${state.role === "cost_owner" ? person(state.data.people, state.owner) : ROLES[state.role].label}</p></div>
    ${content}
  </main>
</div>
<div id="live" class="sr-only" aria-live="polite"></div>`;
}

/**
 * The header bell and its panel. The badge counts what this tab has not shown yet; opening the
 * panel marks everything seen, and items that were new on opening keep a "New" marker.
 * @param {import("../store.js").State} state
 * @param {{notificationsOpen?: boolean, seenNotifications?: Set<string>, newNotifications?: Set<string>}} ui
 */
function renderNotifications(state, ui) {
  const attention = attentionFor(state);
  const activity = activityFor(state);
  const seen = ui.seenNotifications ?? new Set();
  const fresh = ui.newNotifications ?? new Set();
  const unseen = [...attention, ...activity].filter((n) => !seen.has(n.id)).length;
  const label = unseen ? `Notifications, ${unseen} new` : "Notifications";
  /** @param {import("../notifications.js").Notification} n */
  const item = (n) => html`<li class="notification ${n.tone}"><a href="${n.href}" data-action="open-notification">
    <span class="notification-title">${n.title}${fresh.has(n.id) ? html` <span class="pill info">New</span>` : ""}${n.demo ? html` <span class="pill demo">Demo</span>` : ""}</span>
    <span class="notification-detail">${n.detail}</span></a></li>`;
  return html`<div class="notify">
  <button type="button" class="notify-toggle" data-action="toggle-notifications" aria-expanded="${ui.notificationsOpen ? "true" : "false"}"
    aria-controls="notifications-panel" aria-label="${label}" title="${label}">${icon("bell")}${unseen ? html`<span class="notify-badge" aria-hidden="true">${unseen > 9 ? "9+" : String(unseen)}</span>` : ""}</button>
  <section id="notifications-panel" class="notifications" aria-labelledby="notifications-heading" ${ui.notificationsOpen ? "" : html`hidden`}>
    <h2 id="notifications-heading">Notifications</h2>
    <p class="notifications-note">For ${ROLES[state.role].label.toLowerCase()} in ${periodLabel(state.period)}. Shown in this tab only; nothing is emailed or sent.</p>
    ${attention.length ? html`<ul class="notification-list">${attention.map(item)}</ul>` : html`<p class="notifications-empty">You're all caught up.</p>`}
    ${activity.length ? html`<h3>Recent demo activity</h3><ul class="notification-list">${activity.map(item)}</ul>` : ""}
  </section>
</div>`;
}
