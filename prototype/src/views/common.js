// @ts-check
/** Selections every screen shares: the period's ledger and the viewer. */

import { approvalStatus, forPeriod, ledger } from "../domain.js";
import { can } from "../roles.js";
import { actor } from "../store.js";

/** @param {import("../store.js").State} state */
export function periodLines(state) {
  return forPeriod(ledger(state.data.lines, state.data.runs), state.period);
}

/** @param {import("../store.js").State} state */
export function viewer(state) {
  return { seesAllDecisions: can(state.role, "read_all_decisions"), actor: actor(state) ?? "" };
}

/** @param {import("../store.js").State} state @param {import("../domain.js").ExpenseLine} line */
export function statusOf(state, line) {
  return approvalStatus(line, state.decisions, viewer(state));
}

/** Open exceptions that mention a line. @param {import("../store.js").State} state @param {string} lineId */
export function openExceptionsFor(state, lineId) {
  return state.exceptions.filter((x) => x.status !== "resolved" && x.refs.includes(lineId));
}
