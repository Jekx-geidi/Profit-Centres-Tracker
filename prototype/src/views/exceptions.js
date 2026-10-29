// @ts-check
import { html } from "../html.js";
import { can } from "../roles.js";
import { demoTag, notice, person, pill, table } from "./ui.js";

const isUnknown = (x) => x.category === "business_unit_mapping" && /Unknown|uncategorised/.test(x.reason);

/** The views Finance asked for, each a filter over the engine's exception queue. */
export const EXCEPTION_VIEWS = [
  ["unknown", "Unknown classifications", isUnknown],
  ["ownership", "Missing ownership", (x) => x.category === "ownership"],
  ["duplicates", "Duplicate source records", null],
  ["conflicts", "Conflicting source versions", (x) => x.category === "conflicting_records"],
  ["unmatched", "Unmatched financial evidence", (x) => x.category === "bank_matching"],
  ["mapping", "Missing cost-centre mappings", (x) => x.category === "business_unit_mapping" && !isUnknown(x)],
  ["entity", "Legal entity not confirmed", (x) => x.category === "legal_entity"],
  ["revenue", "Incomplete revenue evidence", (x) => x.category === "revenue_link"],
];

const TONE = { open: "bad", in_review: "warn", resolved: "good" };

/** @param {import("../store.js").State} state @param {string} tab */
export function renderExceptions(state, tab) {
  const current = EXCEPTION_VIEWS.find(([k]) => k === tab) ?? EXCEPTION_VIEWS[0];
  const count = ([, , f]) => (f ? state.exceptions.filter((x) => f(x) && x.status !== "resolved").length : state.data.duplicates.length);
  const manage = can(state.role, "manage_exceptions");
  return html`
${manage ? notice("Demonstration.", "Assign, review and resolve are simulated in this tab only.", "warn")
  : notice("Read-only for your role.", "Working exceptions is a Finance task in this prototype (an unresolved permission).", "neutral")}
<div class="tabs" role="tablist" aria-label="Exception views">${EXCEPTION_VIEWS.map((v) => html`<button type="button" role="tab"
  id="tab-${v[0]}" aria-controls="panel" aria-selected="${v[0] === current[0] ? "true" : "false"}" tabindex="${v[0] === current[0] ? "0" : "-1"}"
  data-action="tab" data-tab="${v[0]}">${v[1]} <span class="count">${count(v)}</span></button>`)}</div>
<section id="panel" role="tabpanel" aria-labelledby="tab-${current[0]}">
  ${current[0] === "duplicates" ? duplicates(state) : items(state, current[2], manage)}
</section>`;
}

function duplicates(state) {
  return html`<p class="note">Exact duplicates are collapsed automatically and counted once; they are listed so Finance can see it happened.</p>
  ${table("Duplicate source records", ["Source", "What happened", "Copies collapsed", "Effect"],
    state.data.duplicates.map((d) => [d.source, d.kind, String(d.count), d.detail]), "No duplicates were found.")}`;
}

function items(state, filter, manage) {
  const list = state.exceptions.filter(filter);
  if (!list.length) return html`<p class="empty" role="status">None found.</p>`;
  const people = Object.keys(state.data.people).filter((p) => !p.startsWith("payments") && !p.startsWith("admin"));
  return html`<ul class="exc-list">${list.map((x) => html`<li class="exc" aria-labelledby="x-${x.id}">
  <div class="ri-head"><h3 id="x-${x.id}">${x.subject}</h3>${pill(x.status.replace("_", " "), TONE[x.status])}</div>
  <p>${x.reason}</p>
  <p class="sub"><strong>Information needed:</strong> ${x.information_needed}</p>
  <p class="sub"><strong>Assigned to:</strong> ${person(state.data.people, x.assignee)} · <strong>Raised:</strong> ${x.raised_at}
    ${x.refs.length ? html` · <strong>References:</strong> ${x.refs.map((r) => html`<code>${r}</code> `)}` : ""}</p>
  ${x.history.length ? html`<details><summary>History (${x.history.length})</summary><ul>${x.history.map((h) =>
    html`<li>${h.at.slice(0, 16).replace("T", " ")} · ${h.action} by ${person(state.data.people, h.by)}${h.note ? `: ${h.note}` : ""} ${demoTag()}</li>`)}</ul></details>` : ""}
  ${manage && x.status !== "resolved" ? html`<div class="actions" role="group" aria-label="Work exception ${x.subject} (demonstration)">
    <label class="inline">Assign to <select data-assignee="${x.id}">${people.map((p) =>
      html`<option value="${p}" ${x.assignee === p ? html`selected` : ""}>${person(state.data.people, p)}</option>`)}</select></label>
    <button type="button" class="secondary" data-action="exception" data-op="assign" data-id="${x.id}">Assign</button>
    ${x.status === "open" ? html`<button type="button" class="secondary" data-action="exception" data-op="review" data-id="${x.id}">Mark in review</button>` : ""}
    <button type="button" data-action="exception" data-op="resolve" data-id="${x.id}">Resolve…</button>
  </div>` : ""}
</li>`)}</ul>`;
}
