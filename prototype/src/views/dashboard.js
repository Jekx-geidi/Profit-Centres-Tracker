// @ts-check
import { completeness, coverage } from "../domain.js";
import { html } from "../html.js";
import { can } from "../roles.js";
import { periodLines, statusOf } from "./common.js";
import { card, currencyTotals, pill, table } from "./ui.js";

/** @param {import("../store.js").State} state */
export function renderDashboard(state) {
  const lines = periodLines(state);
  const c = coverage(lines);
  const statuses = lines.map((l) => statusOf(state, l));
  const awaiting = statuses.filter((s) => s.key === "awaiting" || s.key === "queried").length;
  const hidden = statuses.filter((s) => s.key === "hidden").length;
  const open = state.exceptions.filter((x) => x.status !== "resolved");
  const runs = state.data.runs.filter((r) => r.period === state.period);
  const pct = (n) => (c.total ? `${Math.round((n / c.total) * 100)}%` : "Not available");

  return html`
<div class="grid">
  ${card("Accounting expenses", html`${currencyTotals(lines)}<p class="note">From accounting documents only, each line once
    however often it was imported. Each currency is shown on its own: there is no approved conversion basis.</p>`, "c-exp")}
  ${card("Ownership coverage", html`<p class="big">${c.owned} <span class="of">of ${c.total}</span></p>
    <p>${pct(c.owned)} of lines have an accountable owner.</p>`, "c-own")}
  ${card("Pending cost-owner reviews", html`<p class="big">${awaiting}</p><p>awaiting a decision or clarification.</p>
    ${hidden ? html`<p class="note">${hidden} more are not visible to your role.</p>` : ""}
    <p><a href="#/review">Open the review workspace</a></p>`, "c-pend")}
  ${card("Open exceptions", html`<p class="big">${open.length}</p><p><a href="#/exceptions">See every exception</a></p>`, "c-exc")}
  ${card("Cost-centre coverage", html`<p class="big">${c.centred} <span class="of">of ${c.total}</span></p>
    <p>${pct(c.centred)} of lines have an approved cost centre.</p>`, "c-cc")}
  ${card("Card and bank activity", can(state.role, "read_card_and_bank_evidence")
    ? html`<p>${state.data.card.filter((t) => t.period === state.period).length} Fiscus card rows and
      ${state.data.bank.filter((b) => b.period === state.period).length} bank lines this month.</p>
      <p class="note">Evidence of money moving, never added to expense. <a href="#/register">See the register</a>.</p>`
    : html`<p class="na">Not available to your role: card and bank evidence is visible to Finance only.</p>`, "c-card")}
</div>
<section aria-labelledby="h-runs"><h2 id="h-runs">Recent processing runs</h2>
  ${table(`Import runs for ${state.period}`, ["Run", "Status", "Started (UTC)", "Lines stored", "Note"],
    runs.map((r) => [r.id, pill(r.status, r.status === "succeeded" ? "good" : "bad"), r.started_at.replace("+00:00", "Z"),
      String(r.line_ids.length), r.note || "—"]), `No import run is recorded for ${state.period}.`)}
</section>
<section aria-labelledby="h-warn" class="warnings"><h2 id="h-warn">Data completeness</h2>
  <ul>${completeness(state.data, state.period, lines).map((w) => html`<li>${w}</li>`)}</ul>
</section>`;
}
