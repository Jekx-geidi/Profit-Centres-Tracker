// @ts-check
/**
 * In-app notifications for the demo role: what needs attention in the selected period, derived
 * from the in-memory state, plus recent simulated activity for roles that may read the demo log.
 * Nothing is sent anywhere: no email, push, Teams message or server call. A reload clears them.
 *
 * An id includes the count it reports, so "3 lines await" becoming "2 lines await" shows as new.
 */

import { can } from "./roles.js";
import { actor } from "./store.js";
import { periodLines, statusOf } from "./views/common.js";

/**
 * @typedef {{ id: string, tone: "warn"|"bad"|"info"|"neutral", title: string, detail: string, href: string, demo?: boolean }} Notification
 */

/** @param {number} n @param {string} one @param {string} many */
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

/** @param {import("./store.js").State} state @returns {Notification[]} */
export function attentionFor(state) {
  const lines = periodLines(state);
  const me = actor(state) ?? "";
  const open = state.exceptions.filter((x) => x.status !== "resolved");
  const scope = `${state.period}:${state.role}:${me}`;
  /** @type {Notification[]} */
  const out = [];

  if (can(state.role, "decide_own_lines")) {
    const mine = lines.filter((l) => l.owner === me);
    const awaiting = mine.filter((l) => statusOf(state, l).key === "awaiting").length;
    if (awaiting) out.push({ id: `own-awaiting:${scope}:${awaiting}`, tone: "warn", href: "#/review",
      title: `${plural(awaiting, "line awaits", "lines await")} your decision`,
      detail: "Recognise each cost, ask a question or reject it." });
    const flagged = mine.filter((l) => open.some((x) => x.refs.includes(l.line_id))).length;
    if (flagged) out.push({ id: `own-flagged:${scope}:${flagged}`, tone: "info", href: "#/review",
      title: `${plural(flagged, "of your lines has", "of your lines have")} an open exception`,
      detail: "Finance is checking it; your decision is still yours to make." });
  }

  if (can(state.role, "manage_exceptions")) {
    const unassigned = open.filter((x) => !x.assignee).length;
    if (open.length) out.push({ id: `exceptions:${scope}:${open.length}:${unassigned}`, tone: "warn", href: "#/exceptions",
      title: plural(open.length, "open exception", "open exceptions"),
      detail: unassigned ? `${unassigned} not yet assigned.` : "All are assigned." });
    const noOwner = lines.filter((l) => !l.owner).length;
    if (noOwner) out.push({ id: `no-owner:${scope}:${noOwner}`, tone: "bad", href: "#/register",
      title: `${plural(noOwner, "line has", "lines have")} no accountable owner`,
      detail: "Nobody can recognise these costs until an owner is assigned." });
  }

  if (can(state.role, "read_all_decisions")) {
    const awaiting = lines.filter((l) => statusOf(state, l).key === "awaiting").length;
    if (awaiting) out.push({ id: `all-awaiting:${scope}:${awaiting}`, tone: "info", href: "#/register",
      title: `${plural(awaiting, "line is", "lines are")} awaiting a cost-owner decision`,
      detail: "Shown for follow-up; only the owner can decide." });
  }

  if (can(state.role, "propose_mappings")) {
    const proposed = state.proposals.filter((p) => p.status === "proposed").length;
    if (proposed) out.push({ id: `proposals:${scope}:${proposed}`, tone: "info", href: "#/mappings", demo: true,
      title: `${plural(proposed, "mapping proposal awaits", "mapping proposals await")} approval`,
      detail: "Proposed in this tab; not applied to Fiscus." });
  }
  return out;
}

/** The latest simulated actions, newest first, for roles that may read the demo log.
 * @param {import("./store.js").State} state @param {number} [limit] @returns {Notification[]} */
export function activityFor(state, limit = 5) {
  if (!can(state.role, "read_demo_log")) return [];
  return state.log.map((entry, i) => ({ entry, i })).slice(-limit).reverse().map(({ entry, i }) => ({
    id: `log:${i}`, tone: "neutral", href: "#/report", demo: true,
    title: entry.action, detail: `${entry.by} · simulated`,
  }));
}

/** Every notification the current view would show. @param {import("./store.js").State} state */
export const notificationsFor = (state) => [...attentionFor(state), ...activityFor(state)];
