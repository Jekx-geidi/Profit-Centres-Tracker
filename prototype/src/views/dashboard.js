// @ts-check
import { completeness, coverage, ledger } from "../domain.js";
import { html } from "../html.js";
import { can } from "../roles.js";
import { periodLines, statusOf } from "./common.js";
import { countBars, coverageMeter, expenseTrends, reviewDonut } from "./dashboard-charts.js";
import { EXCEPTION_VIEWS } from "./exceptions.js";
import { currencyTotals, pill, table } from "./ui.js";
import { icon } from "./icons.js";

/** @param {import("../store.js").State} state */
export function renderDashboard(state) {
  const lines = periodLines(state);
  const c = coverage(lines);
  const statuses = lines.map((l) => statusOf(state, l));
  const awaiting = statuses.filter((s) => s.key === "awaiting" || s.key === "queried").length;
  const hidden = statuses.filter((s) => s.key === "hidden").length;
  const open = state.exceptions.filter((x) => x.status !== "resolved");
  const runs = state.data.runs.filter((r) => r.period === state.period);
  const periods = [...new Set([...state.data.meta.periods, state.period])].sort().filter((p) => p <= state.period).slice(-6);
  const history = ledger(state.data.lines, state.data.runs).filter((l) => periods.includes(l.period));
  const pct = (n) => c.total ? `${Math.round(n / c.total * 100)}%` : "Not available";
  const groups = [
    { label: "Approved", keys: ["approved", "auto-approved-by-rule"], tone: "navy" },
    { label: "Covered by rule", keys: ["covered"], tone: "blue" },
    { label: "Awaiting decision", keys: ["awaiting"], tone: "orange" },
    { label: "Clarification requested", keys: ["queried"], tone: "orange-outline" },
    { label: "Rejected", keys: ["rejected"], tone: "navy-outline" },
    { label: "No owner", keys: ["no_owner"], tone: "muted" },
    { label: "Not visible to your role", keys: ["hidden"], tone: "muted" },
  ].map((g) => ({ ...g, count: statuses.filter((s) => g.keys.includes(s.key)).length }));
  const categories = EXCEPTION_VIEWS.filter(([, , filter]) => filter).map(([key, label, filter]) => ({
    label, count: open.filter(filter).length, href: `#/exceptions?tab=${key}`,
  })).sort((a, b) => b.count - a.count);

  return html`
<div class="dashboard">
  <div class="dashboard-metrics">
    <section class="metric expense-metric" aria-labelledby="c-exp"><h2 id="c-exp">${icon("wallet-money")}<span>Accounting expenses</span></h2>
      <svg class="expense-card-art" viewBox="0 0 256 256" fill="none" aria-hidden="true" focusable="false">
        <g transform="translate(52 19) scale(1.4)" fill="currentColor"><path d="M46 4H66V20C79 21 88 24 95 27L87 53L64 46V37L35 55L64 71V62C84 68 98 79 98 98C98 119 84 132 66 137V152H46V138C32 138 18 134 6 129L14 104C23 108 34 112 46 112V123L73 105L46 89V97C23 90 9 78 9 59C9 37 23 25 46 20Z"/></g>
      </svg>
      ${currencyTotals(lines)}<p>Selected month · each currency kept separate</p><a href="#/register">View expense register</a>
    </section>
    <section class="metric" aria-labelledby="c-own"><h2 id="c-own">${icon("user-check-rounded")}<span>Ownership coverage</span></h2>
      <p class="metric-value ${c.total ? "" : "metric-unavailable"}">${pct(c.owned)}</p>${coverageMeter(c.owned, c.total, "Ownership coverage")}
      <p class="metric-description">${c.owned} of ${c.total} lines have an owner</p>
      <span class="metric-foot">${c.total - c.owned} without an accountable owner</span>
    </section>
    <section class="metric" aria-labelledby="c-pend"><h2 id="c-pend">${icon("checklist")}<span>Pending cost-owner reviews</span></h2>
      <p class="metric-value">${awaiting}<span class="metric-unit">lines</span></p>
      <p class="metric-description">Awaiting a decision or clarification</p>
      <a class="metric-foot" href="#/review">Open the review workspace</a>
      ${hidden ? html`<p class="note">${hidden} more are not visible to your role.</p>` : ""}
    </section>
    <section class="metric exception-metric" aria-labelledby="c-exc"><h2 id="c-exc">${icon("danger-triangle")}<span>Open exceptions</span></h2>
      <p class="metric-value">${open.length}<span class="metric-unit">items</span></p>
      <p class="metric-description">Across the full exception queue</p><a class="metric-foot" href="#/exceptions">See every exception</a>
    </section>
  </div>
  <div class="dashboard-analysis">
    <section class="dashboard-panel trend-panel" aria-labelledby="h-trends">
      <div class="panel-heading"><div><h2 id="h-trends">Expense trends</h2><p>Monthly accounting totals, including credits</p></div><span class="panel-context">${periods.length} month${periods.length === 1 ? "" : "s"} in view</span></div>
      ${expenseTrends(history, periods)}
      <p class="panel-note">Each chart uses its own currency and scale. Missing months are left blank.</p>
    </section>
    <section class="dashboard-panel" aria-labelledby="h-status">
      <div class="panel-heading"><div><h2 id="h-status">Review progress</h2><p>Selected month · accounting line counts</p></div></div>
      ${reviewDonut(groups)}<a class="panel-link" href="#/review">View cost-owner reviews</a>
    </section>
  </div>
  <div class="dashboard-analysis dashboard-secondary">
    <section class="dashboard-panel" aria-labelledby="h-exceptions">
      <div class="panel-heading"><div><h2 id="h-exceptions">Where attention is needed</h2><p>Open exceptions by category · all periods</p></div><a href="#/exceptions">View queue</a></div>
      ${open.length ? countBars(categories.filter((r) => r.count), "Open exception counts by category", "orange") : html`<p class="empty">No open exceptions in the queue.</p>`}
    </section>
    <section class="dashboard-panel" aria-labelledby="h-coverage">
      <div class="panel-heading"><div><h2 id="h-coverage">Allocation readiness</h2><p>Selected month · accounting lines</p></div></div>
      <div class="readiness-row"><div><span>Accountable owner</span><strong>${pct(c.owned)}</strong></div>${coverageMeter(c.owned, c.total, "Accountable owner")}<p>${c.owned} of ${c.total} lines assigned</p></div>
      <div class="readiness-row"><div><span>Approved cost centre</span><strong>${pct(c.centred)}</strong></div>${coverageMeter(c.centred, c.total, "Cost-centre coverage")}<p>${c.centred} of ${c.total} lines assigned</p></div>
      <div class="evidence-summary"><h3>Card and bank activity</h3>${can(state.role, "read_card_and_bank_evidence")
        ? html`<p><strong>${state.data.card.filter((t) => t.period === state.period).length}</strong> Fiscus card rows · <strong>${state.data.bank.filter((b) => b.period === state.period).length}</strong> bank lines</p><p class="note">Evidence of money moving, never added to expense.</p>`
        : html`<p class="na">Not available to your role: card and bank evidence is visible to Finance only.</p>`}</div>
    </section>
  </div>
<section class="dashboard-panel runs-panel" aria-labelledby="h-runs"><div class="panel-heading"><div><h2 id="h-runs">Recent processing runs</h2><p>Import activity for the selected reporting month</p></div>${pill(`${runs.filter((r) => r.status === "succeeded").length} succeeded`, "good")}</div>
  ${table(`Import runs for ${state.period}`, ["Run", "Status", "Started (UTC)", "Lines stored", "Note"],
    runs.map((r) => [r.id, pill(r.status, r.status === "succeeded" ? "good" : "bad"), r.started_at.replace("+00:00", "Z"),
      String(r.line_ids.length), r.note || "None"]), `No import run is recorded for ${state.period}.`)}
</section>
<section aria-labelledby="h-warn" class="warnings dashboard-warnings"><h2 id="h-warn">Data completeness</h2>
  <ul>${completeness(state.data, state.period, lines).map((w) => html`<li>${w}</li>`)}</ul>
</section></div>`;
}
