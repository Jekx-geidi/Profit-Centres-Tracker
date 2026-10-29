// @ts-check
/**
 * Domain types and calculations for the prototype. The financial rules themselves (ownership,
 * rule coverage, exceptions, card spend, mapping states) are computed by the Python engine
 * and arrive in the dataset; this module only counts, groups and presents them.
 *
 * Money is integer cents in BigInt. Totals are only ever kept per currency.
 */

/**
 * @typedef {{ line_id: string, source_system: string, source_id: string, line_index: number, entity: string,
 *   supplier: string, description: string, account_code: string, amount: string, currency: string, date: string,
 *   period: string, withholding_tax: string, recurring_class: string, owner: string|null, owner_confidence: string|null,
 *   owner_evidence: string|null, centre: string|null, rule: string|null, rule_note: string }} ExpenseLine
 * @typedef {{ period: string, line_id: string, owner: string, decision: string, rule_id: string|null,
 *   decided_at: string, channel: string, note: string, demo?: boolean }} Decision
 * @typedef {{ id: string, raised_at: string, category: string, subject: string, reason: string,
 *   information_needed: string, owner: string|null, refs: string[], status: string, assignee?: string|null,
 *   history?: {at: string, by: string, action: string, note: string}[] }} FinancialException
 * @typedef {{ key: string, wise_reference: string, account: string, type: string, parent: string|null, date: string,
 *   period: string, timestamp_utc: string, amount: string, currency: string, payee: string, business_unit: string|null,
 *   categorisation: string, mapping_status: string|null, centre: string|null, entity: string|null, state: string }} CardActivity
 * @typedef {{ id: string, period: string, kind: string, status: string, operator: string, started_at: string,
 *   note: string, inputs: {label: string, file: string, sha256: string}[], line_ids: string[] }} ProcessingRun
 * @typedef {{ meta: any, people: Record<string, string>, lines: ExpenseLine[], decisions: Decision[],
 *   exceptions: FinancialException[], card: CardActivity[], bank: any[], rules: any[], mappings: any[],
 *   fiscus_business_units: string[], runs: ProcessingRun[], duplicates: any[] }} Dataset
 */

export const DECISIONS = ["approved", "rejected", "queried"];

/** @param {string} amount "1250.00" or "-30.00" @returns {bigint} */
export function cents(amount) {
  const m = /^(-?)(\d+)\.(\d{2})$/.exec(String(amount));
  if (!m) throw new Error(`not a two-decimal amount: ${amount}`);
  const value = BigInt(m[2]) * 100n + BigInt(m[3]);
  return m[1] ? -value : value;
}

/** @param {bigint} value @returns {string} "1,250.00" */
export function formatCents(value) {
  const negative = value < 0n;
  const abs = negative ? -value : value;
  const whole = (abs / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative ? "-" : ""}${whole}.${(abs % 100n).toString().padStart(2, "0")}`;
}

/**
 * One row per accounting line, however many runs imported it. Lines must come from a
 * succeeded run; a second copy of a line_id is never counted twice.
 * @param {ExpenseLine[]} lines @param {ProcessingRun[]} runs @returns {ExpenseLine[]}
 */
export function ledger(lines, runs) {
  const imported = new Set(runs.filter((r) => r.status === "succeeded").flatMap((r) => r.line_ids));
  const seen = new Set();
  return lines.filter((l) => {
    if (!imported.has(l.line_id) || seen.has(l.line_id)) return false;
    seen.add(l.line_id);
    return true;
  });
}

/** @param {{amount: string, currency: string}[]} rows @returns {{currency: string, cents: bigint, count: number}[]} */
export function totalsByCurrency(rows) {
  /** @type {Map<string, {currency: string, cents: bigint, count: number}>} */
  const totals = new Map();
  for (const r of rows) {
    const t = totals.get(r.currency) ?? { currency: r.currency, cents: 0n, count: 0 };
    t.cents += cents(r.amount);
    t.count += 1;
    totals.set(r.currency, t);
  }
  return [...totals.values()].sort((a, b) => a.currency.localeCompare(b.currency));
}

/** Latest decision for a line in a period. @param {Decision[]} decisions */
export function effectiveDecision(decisions, lineId, period) {
  let best = null;
  for (const d of decisions) {
    if (d.line_id === lineId && d.period === period && (!best || d.decided_at >= best.decided_at)) best = d;
  }
  return best;
}

/**
 * Approval status of a line as a given viewer may see it.
 * @param {ExpenseLine} line @param {Decision[]} decisions
 * @param {{seesAllDecisions: boolean, actor: string}} viewer
 * @returns {{key: string, label: string, tone: string, decision: Decision|null}}
 */
export function approvalStatus(line, decisions, viewer) {
  if (!line.owner) return { key: "no_owner", label: "No owner", tone: "bad", decision: null };
  if (!viewer.seesAllDecisions && line.owner !== viewer.actor) {
    return { key: "hidden", label: "Not visible to your role", tone: "neutral", decision: null };
  }
  const d = effectiveDecision(decisions, line.line_id, line.period);
  if (d) {
    const labels = { approved: ["Approved", "good"], rejected: ["Rejected", "bad"], queried: ["Clarification requested", "warn"],
      "auto-approved-by-rule": ["Approved by rule", "good"] };
    const [label, tone] = labels[d.decision] ?? [d.decision, "neutral"];
    return { key: d.decision, label, tone, decision: d };
  }
  if (line.rule) return { key: "covered", label: `Covered by rule ${line.rule}`, tone: "info", decision: null };
  return { key: "awaiting", label: "Awaiting decision", tone: "neutral", decision: null };
}

/** @param {ExpenseLine[]} lines */
export function coverage(lines) {
  return {
    total: lines.length,
    owned: lines.filter((l) => l.owner).length,
    centred: lines.filter((l) => l.centre).length,
  };
}

/**
 * Three different things the screens must never confuse.
 * @param {{amount?: string|null, available?: boolean, unknown?: boolean}} v
 * @returns {{kind: "unavailable"|"unknown"|"value", text: string}}
 */
export function presentValue(v) {
  if (v.available === false) return { kind: "unavailable", text: "Not available" };
  if (v.unknown) return { kind: "unknown", text: "Unknown" };
  return { kind: "value", text: formatCents(cents(v.amount ?? "0.00")) };
}

/**
 * Data-completeness warnings for a period.
 * @param {Dataset} data @param {string} period @param {ExpenseLine[]} lines
 * @returns {string[]}
 */
export function completeness(data, period, lines) {
  const out = [];
  const runs = data.runs.filter((r) => r.period === period);
  const ok = runs.filter((r) => r.status === "succeeded");
  if (!runs.length) out.push(`No import run is recorded for ${period}; there may be no data for this month yet.`);
  else if (!ok.length) out.push(`Every import for ${period} failed; nothing was stored.`);
  const failed = runs.filter((r) => r.status === "failed").length;
  if (failed) out.push(`${failed} failed import attempt(s) for ${period} were rolled back.`);
  if (ok.length > 1) out.push(`${ok.length} successful imports cover ${period}; each line is still counted once.`);
  const c = coverage(lines);
  if (c.total && c.owned < c.total) out.push(`${c.total - c.owned} line(s) have no accountable owner.`);
  if (c.total && c.centred < c.total) out.push(`${c.total - c.centred} line(s) have no approved cost centre.`);
  const noEntity = data.card.filter((t) => t.period === period && !t.entity).length;
  if (noEntity) out.push(`${noEntity} card row(s) belong to a balance whose legal entity Finance has not confirmed.`);
  if (!data.mappings.some((m) => m.status === "approved" && m.effective_from <= `${period}-31` &&
      (!m.effective_to || m.effective_to >= `${period}-01`))) {
    out.push("No approved Business Unit mapping is in force this month.");
  }
  out.push("Card and bank activity is evidence of money moving, not accounting expense; it is never added to expense totals.");
  return out;
}

/** @param {ExpenseLine[]} lines @param {string} period */
export function forPeriod(lines, period) {
  return lines.filter((l) => l.period === period);
}
