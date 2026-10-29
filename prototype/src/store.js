// @ts-check
/**
 * Prototype state and its transitions. Pure functions: each returns { state, error } and never
 * mutates its input. Every simulated action is marked demo and written to an in-memory demo
 * log; nothing leaves the browser tab and a reload discards it all.
 *
 * The transitions copy the database's rules (docs/DATABASE.md): only the accountable owner
 * decides a line; a rejection or query needs a note; history is append-only; an exception is
 * resolved once; a mapping is proposed, never imposed on Fiscus.
 */

import { DECISIONS } from "./domain.js";
import { can, ROLES } from "./roles.js";

/**
 * @typedef {import("./domain.js").Dataset} Dataset
 * @typedef {{ data: Dataset, role: string, owner: string, period: string, decisions: any[], exceptions: any[],
 *   proposals: any[], log: any[] }} State
 */

/** @param {Dataset} data @returns {State} */
export function initialState(data) {
  const owners = [...new Set(data.lines.map((l) => l.owner).filter(Boolean))].sort();
  return {
    data,
    role: "finance",
    owner: owners[0] ?? "",
    period: data.meta.periods[data.meta.periods.length - 1],
    decisions: data.decisions.map((d) => ({ ...d })),
    exceptions: data.exceptions.map((x) => ({ ...x, assignee: null, history: [] })),
    proposals: [],
    log: [],
  };
}

/** @param {State} state */
export function actor(state) {
  return state.role === "cost_owner" ? state.owner : ROLES[state.role].actor;
}

/** @param {State} state @param {Record<string, any>} patch */
function next(state, patch, entry) {
  return { state: { ...state, ...patch, log: entry ? [...state.log, entry] : state.log }, error: null };
}

const refuse = (state, error) => ({ state, error });

/** @param {State} state @param {string} role */
export function setRole(state, role) {
  return ROLES[role] ? next(state, { role }) : refuse(state, `Unknown role ${role}`);
}

/** @param {State} state @param {string} period */
export function setPeriod(state, period) {
  return state.data.meta.periods.includes(period) ? next(state, { period }) : refuse(state, `No data for ${period}`);
}

/** @param {State} state @param {string} owner */
export function setOwner(state, owner) {
  return state.data.lines.some((l) => l.owner === owner) ? next(state, { owner }) : refuse(state, `${owner} owns no lines`);
}

/**
 * A cost owner records a decision on one of their own lines (simulated).
 * @param {State} state @param {{lineId: string, decision: string, note?: string, at: string}} input
 */
export function recordDecision(state, { lineId, decision, note = "", at }) {
  if (!can(state.role, "decide_own_lines")) return refuse(state, "Only a cost owner can record a cost decision.");
  const line = state.data.lines.find((l) => l.line_id === lineId);
  if (!line) return refuse(state, "That expense line does not exist.");
  if (line.owner !== actor(state)) return refuse(state, "Only the line's accountable owner can decide it.");
  if (!DECISIONS.includes(decision)) return refuse(state, `Unknown decision ${decision}.`);
  if (decision !== "approved" && !note.trim()) return refuse(state, "A rejection or a clarification request needs a note.");
  const record = { period: line.period, line_id: lineId, owner: actor(state), decision, rule_id: null, decided_at: at,
    channel: "prototype demo", note: note.trim(), demo: true };
  return next(state, { decisions: [...state.decisions, record] },
    { at, by: actor(state), action: `${decision} ${lineId}`, demo: true });
}

const EXCEPTION_FLOW = { open: ["assign", "review", "resolve"], in_review: ["assign", "resolve"], resolved: [] };

/**
 * Finance works an exception (simulated): assign, mark in review, resolve once with a note.
 * @param {State} state @param {{id: string, action: string, assignee?: string, note?: string, at: string}} input
 */
export function exceptionAction(state, { id, action, assignee = "", note = "", at }) {
  if (!can(state.role, "manage_exceptions")) return refuse(state, "Only Finance can work exceptions in this prototype.");
  const x = state.exceptions.find((e) => e.id === id);
  if (!x) return refuse(state, "That exception does not exist.");
  if (!EXCEPTION_FLOW[x.status].includes(action)) return refuse(state, `An exception that is ${x.status.replace("_", " ")} cannot be ${action}d.`);
  if (action === "assign" && !assignee) return refuse(state, "Choose who it is assigned to.");
  if (action === "resolve" && !note.trim()) return refuse(state, "Resolving needs a note saying how.");
  const status = action === "resolve" ? "resolved" : "in_review";
  const updated = { ...x, status, assignee: action === "assign" ? assignee : x.assignee,
    history: [...x.history, { at, by: actor(state), action, note: note.trim() || (assignee ? `to ${assignee}` : "") }] };
  return next(state, { exceptions: state.exceptions.map((e) => (e.id === id ? updated : e)) },
    { at, by: actor(state), action: `${action} ${id}`, demo: true });
}

/**
 * Finance proposes a Business Unit → cost-centre mapping (simulated). It is a proposal beside
 * Fiscus's classification, never a change to it, and it is never applied without approval.
 * @param {State} state @param {{businessUnit: string, centre: string, effectiveFrom: string, at: string}} input
 */
export function proposeMapping(state, { businessUnit, centre, effectiveFrom, at }) {
  if (!can(state.role, "propose_mappings")) return refuse(state, "Only Finance can propose a mapping in this prototype.");
  if (!state.data.fiscus_business_units.includes(businessUnit)) return refuse(state, "That is not one of Fiscus's Business Units.");
  if (businessUnit.toLowerCase() === "unknown") return refuse(state, "\"Unknown\" is never mapped to a cost centre.");
  if (!/^CC-[A-Z0-9-]{2,30}$/.test(centre)) return refuse(state, "Use a cost-centre code such as CC-DEMO-IT.");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(effectiveFrom)) return refuse(state, "Give the date it takes effect.");
  const proposal = { source_system: "fiscus", business_unit: businessUnit, centre, effective_from: effectiveFrom,
    effective_to: null, status: "proposed", evidence: "prototype demo", approved_by: null, demo: true };
  return next(state, { proposals: [...state.proposals, proposal] },
    { at, by: actor(state), action: `proposed ${businessUnit} → ${centre}`, demo: true });
}
