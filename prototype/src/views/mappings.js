// @ts-check
import { html } from "../html.js";
import { can } from "../roles.js";
import { demoTag, notice, pill, table } from "./ui.js";

const STATUS_LABEL = {
  mapped: ["Mapped", "good"], proposed_not_approved: ["Proposal only", "warn"], unmapped: ["Unmapped", "bad"],
  unknown_at_source: ["Unknown in Fiscus", "warn"], uncategorised_at_source: ["Uncategorised in Fiscus", "warn"],
  not_in_source_list: ["Not in Fiscus list", "bad"], ambiguous: ["Ambiguous", "bad"],
};

/** @param {import("../store.js").State} state */
export function mappingCoverage(state) {
  const rows = state.data.card.filter((t) => t.period === state.period && t.state === "current");
  const counts = {};
  for (const t of rows) {
    const key = t.mapping_status ?? "not_mapped_kind";
    counts[key] = (counts[key] ?? 0) + 1;
  }
  return { rows, counts, mapped: counts.mapped ?? 0 };
}

/** @param {import("../store.js").State} state */
export function renderMappings(state) {
  const { rows, counts, mapped } = mappingCoverage(state);
  const conflicts = state.data.card.filter((t) => t.period === state.period && t.state === "conflict");
  const register = [...state.data.mappings, ...state.proposals];
  const evidence = can(state.role, "read_card_and_bank_evidence");
  return html`
<section aria-labelledby="h-fbu"><h2 id="h-fbu">Fiscus Business Units</h2>
  <p class="note">Fiscus owns this list and the Business Unit on every card payment. Profit Centres never changes them; it only
    records how a Business Unit maps to a cost centre once Finance approves it.</p>
  <ul class="chips" aria-label="Business Units in Fiscus">${state.data.fiscus_business_units.map((u) =>
    html`<li>${u === "Unknown" ? html`${u} <span class="sub">(parked; never mapped)</span>` : u}</li>`)}</ul>
</section>
<section aria-labelledby="h-reg"><h2 id="h-reg">Proposed Profit Centres mapping</h2>
  ${table("Business Unit → cost-centre mappings", ["Business Unit", "Cost centre", "Effective", "Status", "Evidence"],
    register.map((m) => [m.business_unit, m.centre || "—", `${m.effective_from} to ${m.effective_to ?? "open"}`,
      html`${pill(m.status, m.status === "approved" ? "good" : m.status === "proposed" ? "warn" : "neutral")} ${m.demo ? demoTag() : ""}`,
      m.evidence]), "No mappings recorded.")}
  ${can(state.role, "propose_mappings") ? proposeForm(state) : notice("Read-only for your role.", "Proposing a mapping is a Finance task in this prototype.", "neutral")}
</section>
<section aria-labelledby="h-cov"><h2 id="h-cov">Mapping coverage, ${state.period}</h2>
  ${evidence ? html`<p><strong>${mapped}</strong> of ${rows.length} current card rows map to an approved cost centre.</p>
    <ul class="plain">${Object.entries(counts).sort().map(([k, n]) => html`<li>${pill(...(STATUS_LABEL[k] ?? [k.replaceAll("_", " "), "neutral"]))} ${n}</li>`)}</ul>
    ${table("Unmapped and conflicting records", ["Wise reference", "Fiscus Business Unit", "Problem"],
      [...rows.filter((t) => t.mapping_status !== "mapped"), ...conflicts].map((t) => [html`<code>${t.wise_reference}</code>`,
        t.business_unit ?? "(none)", t.state === "conflict" ? pill("Conflicting versions: not used", "bad")
          : pill(...(STATUS_LABEL[t.mapping_status] ?? ["—", "neutral"]))]), "Every card row this month is mapped.")}`
    : html`<p class="na">Not available to your role: coverage is measured on card evidence, which is Finance-only.</p>`}
</section>`;
}

function proposeForm(state) {
  const units = state.data.fiscus_business_units.filter((u) => u !== "Unknown");
  return html`<form class="propose" data-form="propose" aria-labelledby="h-prop">
  <h3 id="h-prop">Propose a mapping ${demoTag()}</h3>
  <label>Fiscus Business Unit<select name="businessUnit" required>${units.map((u) => html`<option>${u}</option>`)}</select></label>
  <label>Cost centre code<input name="centre" required pattern="CC-[A-Z0-9-]{2,30}" placeholder="CC-DEMO-FIN"></label>
  <label>Effective from<input name="effectiveFrom" type="date" required value="${state.period}-01"></label>
  <button type="submit">Add proposal</button>
  <p class="note">A proposal is never applied. Approval (by whom is still undecided) and GEIDIMCP-48's centre list come first.</p>
</form>`;
}
