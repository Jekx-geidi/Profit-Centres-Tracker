// @ts-check
import { cents, formatCents } from "../domain.js";
import { html } from "../html.js";
import { can } from "../roles.js";
import { actor } from "../store.js";
import { openExceptionsFor, periodLines, statusOf } from "./common.js";
import { demoTag, money, notice, person, pill, table } from "./ui.js";

/** @param {import("../store.js").State} state */
export function renderReview(state) {
  const people = state.data.people;
  if (!can(state.role, "decide_own_lines")) {
    const lines = periodLines(state);
    const pending = lines.filter((l) => ["awaiting", "queried"].includes(statusOf(state, l).key));
    return html`${notice("Read-only for your role.", "Only a line's accountable cost owner can record a decision. Switch the demo role to Cost owner to try it.", "neutral")}
    ${can(state.role, "read_all_decisions") ? table(`Lines waiting for their owner, ${state.period}`, ["Supplier", "Owner", "Amount", "Status"],
      pending.map((l) => [l.supplier, person(people, l.owner), money(l.currency, formatCents(cents(l.amount))),
        pill(statusOf(state, l).label, statusOf(state, l).tone)]), "Nothing is waiting this month.")
      : html`<p class="na">Not available to your role: decisions are visible to Finance, reviewers and administrators.</p>`}`;
  }

  const me = actor(state);
  const mine = periodLines(state).filter((l) => l.owner === me);
  const history = state.decisions.filter((d) => d.owner === me).sort((a, b) => (a.decided_at < b.decided_at ? 1 : -1));
  return html`
${notice("Demonstration.", "Approve, Reject and Request clarification are simulated in this tab. Nothing is saved, sent or written to a database.", "warn")}
<p class="sub">${mine.length} of your lines are dated in ${state.period}. A decision means "I recognise this cost and it is still needed";
  it is not payment approval.</p>
${mine.length ? html`<ul class="review-list">${mine.map((line) => reviewItem(state, line))}</ul>`
  : html`<p class="empty" role="status">You have no lines dated in ${state.period}.</p>`}
<section aria-labelledby="h-hist"><h2 id="h-hist">Your previous decisions</h2>
  ${table("Your decisions, newest first", ["Decided", "Line", "Period", "Decision", "Note", "Source"],
    history.map((d) => [d.decided_at.replace("T", " ").slice(0, 16), html`<code>${d.line_id}</code>`, d.period,
      d.decision, d.note || "—", d.demo ? demoTag() : "recorded"]), "You have no decisions yet.")}
</section>`;
}

/** @param {import("../store.js").State} state @param {import("../domain.js").ExpenseLine} line */
function reviewItem(state, line) {
  const status = statusOf(state, line);
  const issues = openExceptionsFor(state, line.line_id);
  const earlier = state.decisions.filter((d) => d.line_id === line.line_id).sort((a, b) => (a.decided_at < b.decided_at ? -1 : 1));
  const label = `${line.supplier}, ${line.currency} ${formatCents(cents(line.amount))}, ${line.date}`;
  return html`<li class="review-item" aria-labelledby="ri-${line.line_id}">
  <div class="ri-head"><h3 id="ri-${line.line_id}">${line.supplier}</h3>${pill(status.label, status.tone)}</div>
  <dl class="facts">
    <div><dt>Amount</dt><dd>${money(line.currency, formatCents(cents(line.amount)))}</dd></div>
    <div><dt>Date</dt><dd>${line.date}</dd></div>
    <div><dt>Entity</dt><dd>${line.entity}</dd></div>
    <div><dt>Cost centre</dt><dd>${line.centre ?? "Unallocated"}</dd></div>
    <div><dt>Source</dt><dd>${line.source_system}:${line.source_id} line ${line.line_index}</dd></div>
    <div><dt>Standing rule</dt><dd>${line.rule ? `Covered by ${line.rule}` : line.rule_note || "None"}</dd></div>
  </dl>
  ${issues.length ? html`<p class="warn-text">Open exceptions: ${issues.map((x) => x.reason).join("; ")}</p>` : ""}
  ${earlier.length ? html`<details><summary>Earlier decisions on this line (${earlier.length})</summary><ul>${earlier.map((d) =>
    html`<li>${d.decided_at.slice(0, 16).replace("T", " ")}: ${d.decision}${d.note ? ` (${d.note})` : ""} ${d.demo ? demoTag() : ""}</li>`)}</ul></details>` : ""}
  <div class="actions" role="group" aria-label="Decide on ${label} (demonstration)">
    <button type="button" data-action="decide" data-decision="approved" data-line="${line.line_id}">Approve</button>
    <button type="button" class="secondary" data-action="decide" data-decision="queried" data-line="${line.line_id}">Request clarification</button>
    <button type="button" class="danger" data-action="decide" data-decision="rejected" data-line="${line.line_id}">Reject</button>
    <button type="button" class="link" data-action="evidence" data-line="${line.line_id}">View evidence</button>
  </div>
</li>`;
}
