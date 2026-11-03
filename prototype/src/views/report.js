// @ts-check
import { cents, completeness, coverage, formatCents, totalsByCurrency } from "../domain.js";
import { html } from "../html.js";
import { can, UNRESOLVED } from "../roles.js";
import { EXCEPTION_VIEWS } from "./exceptions.js";
import { periodLines, statusOf } from "./common.js";
import { card, currencyTotals, demoTag, money, person, pill, table } from "./ui.js";

/** @param {import("../store.js").State} state */
export function renderReport(state, downloadable = true) {
  const lines = periodLines(state);
  const c = coverage(lines);
  const counts = {};
  for (const l of lines) {
    const s = statusOf(state, l);
    const key = s.label.startsWith("Covered by rule") ? "Covered by rule" : s.label;
    counts[key] = (counts[key] ?? 0) + 1;
  }
  const decided = lines.filter((l) => ["approved", "rejected", "covered", "auto-approved-by-rule"].includes(statusOf(state, l).key)).length;
  const cardRows = state.data.card.filter((t) => t.period === state.period && t.state === "current");
  const cardTotals = totalsByCurrency(cardRows);
  const fees = (cur) => cardRows.filter((t) => t.currency === cur && t.type === "fee");

  return html`
${downloadable ? html`<section class="report-downloads" aria-labelledby="download-title"><div><h2 id="download-title">Download your report</h2><p>${state.period} · Data visible to your current role. Currency totals remain separate.</p></div><div class="actions"><button type="button" data-action="download-report" data-format="xlsx">Download Excel (.xlsx)</button><button type="button" class="secondary" data-action="download-report" data-format="csv">Download CSV</button><button type="button" class="secondary" data-action="download-report" data-format="html">Download full report</button></div></section>` : ""}
<div class="grid report-summary">
  ${card("Expense totals by currency", currencyTotals(lines), "r-tot")}
  ${card("Approval progress", html`<p class="big">${decided} <span class="of">of ${c.total}</span></p>
    <p>lines approved, rejected or covered by a standing rule.</p>
    <ul class="plain report-status-list">${Object.entries(counts).sort().map(([k, n]) => html`<li><span>${k}</span><strong>${n}</strong></li>`)}</ul>`, "r-app")}
  ${card("Outstanding exceptions", html`<ul class="plain">${EXCEPTION_VIEWS.filter(([, , f]) => f).map(([k, label, f]) =>
    html`<li><a href="#/exceptions" data-action="tab-link" data-tab="${k}">${label}</a>: <strong>${state.exceptions.filter((x) => f(x) && x.status !== "resolved").length}</strong></li>`)}</ul>`, "r-exc")}
  ${card("Completeness", html`<div class="report-coverage"><div><span>Accountable owner</span><strong>${c.owned}<small> / ${c.total}</small></strong></div><div><span>Approved cost centre</span><strong>${c.centred}<small> / ${c.total}</small></strong></div></div>
    <details class="report-quality-notes"><summary>Data quality notes (${completeness(state.data, state.period, lines).length})</summary><ul class="small">${completeness(state.data, state.period, lines).map((w) => html`<li>${w}</li>`)}</ul></details>`, "r-comp")}
</div>
<section aria-labelledby="h-vals"><h2 id="h-vals">Not available, unknown and zero are different</h2>
  ${table("How values are shown", ["Shown as", "Means", "Example this month"], [
    [pill("Not available", "neutral"), "The data needed does not exist here, or your role may not see it.",
      can(state.role, "read_card_and_bank_evidence") ? "Card spend in a currency with no card rows" : "Card spend (Finance-only)"],
    [pill("Unknown", "warn"), "The source holds a value on purpose marked unknown.", "Fiscus Business Unit \"Unknown\" on a parked payment"],
    [money("USD", "0.00"), "A real total of zero.", can(state.role, "read_card_and_bank_evidence")
      ? `Wise fees in USD: ${fees("USD").length ? formatCents(totalsByCurrency(fees("USD"))[0].cents) : "0.00"}` : "Not available to your role"],
  ])}
  ${can(state.role, "read_card_and_bank_evidence") ? html`<p>Card spend this month, as evidence only:
    ${cardTotals.length ? cardTotals.map((t) => html`${money(t.currency, formatCents(t.cents))} `) : "Not available"}</p>` : ""}
</section>
<section aria-labelledby="h-proc"><h2 id="h-proc">Processing history</h2>
  ${table("Every import run, all months", ["Run", "Month", "Status", "Started (UTC)", "Lines", "Input SHA-256"],
    state.data.runs.map((r) => [r.id, r.period, pill(r.status, r.status === "succeeded" ? "good" : "bad"),
      r.started_at.replace("+00:00", "Z"), String(r.line_ids.length), html`<code>${r.inputs[0]?.sha256.slice(0, 16) ?? "—"}</code>`]))}
</section>
${can(state.role, "read_demo_log") ? html`<section aria-labelledby="h-log"><h2 id="h-log">Demonstration log ${demoTag()}</h2>
  ${table("Actions simulated in this tab", ["When", "Who", "What"], state.log.map((e) =>
    [e.at.slice(0, 19).replace("T", " "), person(state.data.people, e.by), e.action]), "No action has been simulated yet.")}</section>` : ""}
<section aria-labelledby="h-open"><h2 id="h-open">Permissions still to decide</h2>
  <ul>${UNRESOLVED.map((u) => html`<li>${u}</li>`)}</ul></section>`;
}

/** Evidence for one line, as the viewer may see it. @param {import("../store.js").State} state @param {string} lineId */
export function renderEvidence(state, lineId) {
  const line = state.data.lines.find((l) => l.line_id === lineId);
  if (!line) return html`<p>That line no longer exists.</p>`;
  const payments = state.data.bank.filter((b) => b.ledger_line_ids.includes(lineId));
  const finance = can(state.role, "read_card_and_bank_evidence");
  const runs = state.data.runs.filter((r) => r.line_ids.includes(lineId));
  return html`<div class="evidence-detail">
  <div class="evidence-overview"><div><p class="evidence-caption">Accounting expense</p><h3>${line.supplier}</h3><p class="evidence-date">${line.date}</p></div><div class="evidence-amount">${money(line.currency, formatCents(cents(line.amount)))}</div></div>
  <section class="evidence-section" aria-labelledby="evidence-source-title"><h3 id="evidence-source-title">Source &amp; ownership</h3><dl class="facts evidence-facts">
    <div><dt>Accounting source</dt><dd>${line.source_system}:${line.source_id}, line ${line.line_index}</dd></div>
    <div><dt>Account code</dt><dd>${line.account_code}</dd></div>
    <div><dt>Amount</dt><dd>${money(line.currency, formatCents(cents(line.amount)))}${line.withholding_tax !== "0" && line.withholding_tax !== "0.00"
      ? html` <span class="sub">(withholding tax ${line.withholding_tax} held separately)</span>` : ""}</dd></div>
    <div><dt>Owner evidence</dt><dd>${line.owner_evidence ?? "No owner"}${line.owner_confidence ? ` (${line.owner_confidence} confidence)` : ""}</dd></div>
    <div><dt>Imported by</dt><dd>${runs.map((r) => r.id).join(", ") || "—"} (stored once)</dd></div>
  </dl></section>
  <section class="evidence-section evidence-payment" aria-labelledby="evidence-payment-title"><h3 id="evidence-payment-title">Payment evidence</h3>
  ${finance ? (payments.length ? html`<ul>${payments.map((b) => html`<li>${b.key}: ${b.class.replaceAll("_", " ")} on ${b.date}
      (${money(b.currency, formatCents(cents(b.amount)))}) <span class="sub">evidence, not a second expense</span></li>`)}</ul>`
      : html`<p class="na">No bank line has been matched to this document.</p>`)
    : html`<div class="evidence-access"><strong>Finance access required</strong><p>Not available to your role: bank and card evidence is visible to Finance only.</p></div>`}</section></div>`;
}
