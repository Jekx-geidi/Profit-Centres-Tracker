// @ts-check
import { cents, formatCents, totalsByCurrency } from "../domain.js";
import { html } from "../html.js";
import { can } from "../roles.js";
import { openExceptionsFor, periodLines, statusOf } from "./common.js";
import { money, notice, person, pill, table } from "./ui.js";

export const PAGE_SIZE = 8;

/** @typedef {{q: string, entity: string, status: string, owner: string, sort: string, dir: string, page: number}} RegisterUi */
export const DEFAULT_REGISTER = { q: "", entity: "", status: "", owner: "", sort: "date", dir: "asc", page: 1 };

/**
 * Filter, sort and page the period's lines. Pure, so it is tested directly.
 * @param {import("../store.js").State} state @param {RegisterUi} f
 */
export function registerRows(state, f) {
  const q = f.q.trim().toLowerCase();
  let rows = periodLines(state).map((line) => ({ line, status: statusOf(state, line) }));
  rows = rows.filter(({ line, status }) =>
    (!q || [line.supplier, line.description, line.source_id, line.line_id, line.entity].some((v) => v.toLowerCase().includes(q)))
    && (!f.entity || line.entity === f.entity)
    && (!f.owner || (f.owner === "(none)" ? !line.owner : line.owner === f.owner))
    && (!f.status || status.key === f.status));
  const key = {
    date: (r) => r.line.date + r.line.line_id,
    supplier: (r) => r.line.supplier.toLowerCase() + r.line.line_id,
    amount: (r) => r.line.currency + String(cents(r.line.amount) + 10n ** 15n).padStart(20, "0"),
    status: (r) => r.status.label + r.line.line_id,
  }[f.sort] ?? ((r) => r.line.date);
  rows.sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0) * (f.dir === "desc" ? -1 : 1));
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const page = Math.min(Math.max(1, f.page), pages);
  return { total: rows.length, pages, page, rows: rows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE) };
}

/** @param {import("../store.js").State} state @param {RegisterUi} f */
export function renderRegister(state, f) {
  const all = periodLines(state);
  const entities = [...new Set(all.map((l) => l.entity))].sort();
  const owners = [...new Set(all.map((l) => l.owner).filter(Boolean))].sort();
  const result = registerRows(state, f);
  const col = (label, sort, num = false) => ({ label, sort, num, dir: f.sort === sort ? f.dir : "" });
  const people = state.data.people;

  const rows = result.rows.map(({ line, status }) => {
    const issues = openExceptionsFor(state, line.line_id);
    return [
      html`<code>${line.source_id}</code><div class="sub">line ${line.line_index} · ${line.period}</div>`,
      html`${line.supplier}<div class="sub">${line.description}</div>`,
      html`<span class="nw">${line.date}</span>`,
      money(line.currency, formatCents(cents(line.amount))),
      line.entity,
      line.centre ?? pill("Unallocated", "neutral"),
      person(people, line.owner),
      pill(status.label, status.tone),
      html`<button type="button" class="link" data-action="evidence" data-line="${line.line_id}"
        aria-label="Evidence for ${line.supplier} ${line.date}">View</button>`,
      issues.length ? pill(`${issues.length} open`, "bad") : "—",
    ];
  });

  return html`
<form class="filters" data-form="register" role="search" aria-label="Filter expenses">
  <label>Search<input type="search" name="q" value="${f.q}" placeholder="Supplier, reference or entity"></label>
  <label>Entity<select name="entity"><option value="">All entities</option>${entities.map((e) =>
    html`<option value="${e}" ${f.entity === e ? html`selected` : ""}>${e}</option>`)}</select></label>
  <label>Owner<select name="owner"><option value="">All owners</option><option value="(none)" ${f.owner === "(none)" ? html`selected` : ""}>No owner</option>
    ${owners.map((o) => html`<option value="${o}" ${f.owner === o ? html`selected` : ""}>${person(people, o)}</option>`)}</select></label>
  <label>Approval<select name="status"><option value="">Any status</option>${[["awaiting", "Awaiting decision"], ["covered", "Covered by rule"],
    ["approved", "Approved"], ["queried", "Clarification requested"], ["rejected", "Rejected"], ["no_owner", "No owner"],
    ["hidden", "Not visible to your role"]].map(([v, l]) => html`<option value="${v}" ${f.status === v ? html`selected` : ""}>${l}</option>`)}</select></label>
  <button type="button" class="secondary" data-action="clear-filters">Clear</button>
</form>
<p class="sub" role="status">${result.total} accounting line${result.total === 1 ? "" : "s"} match. Each is counted once, however many times it was imported.</p>
${table(`Accounting expense lines, ${state.period}`, ["Reference", col("Supplier", "supplier"), col("Date", "date"),
  col("Amount", "amount", true), "Entity", "Cost centre", "Owner", col("Approval", "status"), "Evidence", "Exceptions"],
  rows, "No accounting lines match these filters.")}
${result.pages > 1 ? html`<nav class="pager" aria-label="Pages">
  <button type="button" class="secondary" data-action="page" data-page="${result.page - 1}" ${result.page === 1 ? html`disabled` : ""}>Previous</button>
  <span>Page ${result.page} of ${result.pages}</span>
  <button type="button" class="secondary" data-action="page" data-page="${result.page + 1}" ${result.page === result.pages ? html`disabled` : ""}>Next</button>
</nav>` : ""}
${renderCardActivity(state)}`;
}

/** Fiscus card activity: evidence, never expense, and Finance-only. @param {import("../store.js").State} state */
export function renderCardActivity(state) {
  const head = html`<h2 id="h-card">Fiscus card activity (not accounting expense)</h2>`;
  if (!can(state.role, "read_card_and_bank_evidence")) {
    return html`<section aria-labelledby="h-card">${head}${notice("Not available to your role.",
      "Card and bank evidence holds source account identifiers and is visible to Finance only.", "neutral")}</section>`;
  }
  const rows = state.data.card.filter((t) => t.period === state.period);
  const spend = totalsByCurrency(rows.filter((t) => t.state === "current"));  // conflicts never totalled
  return html`<section aria-labelledby="h-card">${head}
  <p class="note">Wise card payments and fees as Fiscus reports them, by Sydney date. They show money leaving a balance; they are
    <strong>never added to accounting expense</strong>, because Fiscus does not say which Xero document a payment settles.
    Conflicting copies are listed but not totalled.</p>
  <p>Card spend this month (evidence): ${spend.length ? spend.map((t) => html`${money(t.currency, formatCents(t.cents))} `) : "Not available"}</p>
  ${table(`Fiscus card rows, ${state.period}`, ["Wise reference", "Date", "Payee", "Amount", "Fiscus Business Unit", "Mapping", "Entity", "State"],
    rows.map((t) => [html`<code>${t.wise_reference}</code><div class="sub">${t.type}${t.parent ? ` of ${t.parent}` : ""}</div>`,
      t.date, t.payee, money(t.currency, formatCents(cents(t.amount))),
      t.categorisation === "unknown" ? pill("Unknown (parked in Fiscus)", "warn") : t.business_unit ?? pill("Uncategorised in Fiscus", "warn"),
      t.centre ?? (t.mapping_status ? t.mapping_status.replaceAll("_", " ") : "—"), t.entity ?? pill("Not confirmed", "warn"),
      t.state === "conflict" ? pill("Conflict: not totalled", "bad") : pill("Current", "good")]),
    `No Fiscus card activity dated in ${state.period}.`)}
</section>`;
}
