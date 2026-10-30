// @ts-check
import { html } from "../html.js";
import { ROLES } from "../roles.js";
import { actor } from "../store.js";
import { person } from "./ui.js";
import { icon } from "./icons.js";

const ROUTE_ICONS = { dashboard: "widget-2", register: "bill-list", review: "checklist", exceptions: "danger-triangle", mappings: "buildings-2", report: "chart-square" };

export const ROUTES = [
  ["dashboard", "Dashboard"],
  ["register", "Expense register"],
  ["review", "Cost-owner review"],
  ["exceptions", "Exceptions"],
  ["mappings", "Business Units"],
  ["report", "Finance review"],
];

/** @param {string} period */
export function periodLabel(period) {
  const [y, m] = period.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleString("en-AU", { month: "long", year: "numeric", timeZone: "UTC" });
}

/**
 * @param {import("../store.js").State} state
 * @param {{route: string, navOpen: boolean, darkMode?: boolean}} ui
 * @param {any} content Safe HTML for the page
 */
export function renderShell(state, ui, content) {
  const title = (ROUTES.find(([r]) => r === ui.route) ?? ROUTES[0])[1];
  const firstName = state.data.people[actor(state) ?? ""]?.replace(/\(demo\)/gi, "").trim().split(/\s+/)[0] || "there";
  const owners = [...new Set(state.data.lines.map((l) => l.owner).filter(Boolean))].sort();
  return html`
<a class="skip" href="#main">Skip to content</a>
<div class="banner" role="note"><strong>Demonstration only.</strong> Synthetic data. Actions are simulated in this tab and
  never saved or sent. The role switcher is not a sign-in and is not security.</div>
<header class="top" data-nav-open="${ui.navOpen ? "true" : "false"}">
  <div class="brand"><button type="button" class="menu-toggle" data-action="toggle-nav" aria-expanded="${ui.navOpen ? "true" : "false"}"
    aria-controls="main-nav" aria-label="Toggle navigation" title="${ui.navOpen ? "Close navigation" : "Open navigation"}">${icon("hamburger-menu")}</button><img class="logo logo-light" src="assets/profit-centres-logo-russo.svg" alt="Geidi Profit Centres" width="744" height="256"><img class="logo logo-dark" src="assets/profit-centres-logo-russo-dark.svg" alt="Geidi Profit Centres" width="744" height="256"></div>
  <div class="header-actions">
  <form class="controls" data-form="context" aria-label="Demonstration context">
    <label>Demo role (not a sign-in)
      <select name="role" data-action="set-role">${Object.entries(ROLES).map(([key, r]) =>
        html`<option value="${key}" ${state.role === key ? html`selected` : ""}>${r.label}</option>`)}</select></label>
    ${state.role === "cost_owner" ? html`<label>Acting as
      <select name="owner" data-action="set-owner">${owners.map((o) =>
        html`<option value="${o}" ${state.owner === o ? html`selected` : ""}>${person(state.data.people, o)}</option>`)}</select></label>` : ""}
    <label>Reporting period
      <select name="period" data-action="set-period">${state.data.meta.periods.map((p) =>
        html`<option value="${p}" ${state.period === p ? html`selected` : ""}>${periodLabel(p)}</option>`)}</select></label>
  </form>
  <button type="button" class="theme-toggle" data-action="toggle-theme" aria-label="Dark mode" aria-pressed="${ui.darkMode ? "true" : "false"}" title="Switch to ${ui.darkMode ? "light" : "dark"} mode"><span class="theme-moon">${icon("moon")}</span><span class="theme-sun">${icon("sun-2")}</span></button>
  </div>
</header>
<div class="layout">
  <nav class="side" aria-label="Main">
    <ul id="main-nav" class="${ui.navOpen ? "open" : ""}">${ROUTES.map(([route, label]) => html`<li><a href="#/${route}"
      ${ui.route === route ? html`aria-current="page"` : ""}>${icon(ROUTE_ICONS[route])}<span>${label}</span></a></li>`)}</ul>
    <a class="design-credits" href="credits.html">Design credits</a>
  </nav>
  <main id="main" tabindex="-1">
    <div class="page-head">${ui.route === "dashboard" ? html`<p class="page-eyebrow">${title}</p><h1>Welcome back, ${firstName}.</h1>` : html`<h1>${title}</h1>`}<p class="sub">${periodLabel(state.period)} · viewing as
      ${state.role === "cost_owner" ? person(state.data.people, state.owner) : ROLES[state.role].label}</p></div>
    ${content}
  </main>
</div>
<div id="live" class="sr-only" aria-live="polite"></div>`;
}
