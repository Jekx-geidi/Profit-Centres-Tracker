// @ts-check
/**
 * Demonstration sign-in. NOT AUTHENTICATION: there is no password, no token and no server, and
 * anything a browser decides can be changed by its user. It only chooses which synthetic person
 * the prototype shows. In production, sign-in is Microsoft Entra through Supabase Auth, and the
 * database enforces every limit (docs/DATABASE.md §11, migration 0010).
 *
 * Signing in starts a fresh session; signing out discards every simulated action.
 */

import { ROLES } from "./roles.js";
import { initialState, setOwner, setRole } from "./store.js";

export const ADMIN_DEMO_EMAIL = ROLES.admin.actor;
export const ADMIN_DEMO_PASSWORD = "profit-centres-demo";

/**
 * One choice per demo identity: each non-owner role's demo person, then each cost owner.
 * @param {import("./domain.js").Dataset} data
 * @returns {{ value: string, upn: string, name: string, role: string, roleLabel: string }[]}
 */
export function personas(data) {
  const name = (upn) => data.people[upn] ?? upn;
  const fixed = Object.entries(ROLES).filter(([key]) => key !== "cost_owner")
    .map(([key, r]) => ({ value: key, upn: r.actor, name: name(r.actor), role: key, roleLabel: r.label }));
  const owners = [...new Set(data.lines.map((l) => l.owner).filter(Boolean))].sort()
    .map((upn) => ({ value: `cost_owner:${upn}`, upn, name: name(upn), role: "cost_owner", roleLabel: ROLES.cost_owner.label }));
  return [...fixed, ...owners];
}

/**
 * A fresh session for the selected demo identity.
 * @param {import("./domain.js").Dataset} data @param {string} value a persona value
 * @returns {{ state: import("./store.js").State|null, error: string|null }}
 */
export function signIn(data, value) {
  if (!personas(data).some((p) => p.value === value)) return { state: null, error: "Choose a valid demo account." };
  const [role, owner] = value.split(/:(.*)/s);
  let result = setRole(initialState(data), role);
  if (!result.error && owner) result = setOwner(result.state, owner);
  return result.error ? { state: null, error: result.error } : result;
}

/**
 * A demo account, matched case-insensitively. Every synthetic identity uses the shared demo
 * password; this is a local prototype, not server-side authentication.
 * @param {import("./domain.js").Dataset} data @param {string} email
 * @returns {{ value: string|null, error: string|null }}
 */
export function personaForEmail(data, email, password) {
  const wanted = email.trim().toLowerCase();
  if (!wanted) return { value: null, error: "Enter a demo work email." };
  const match = personas(data).find((p) => p.upn.toLowerCase() === wanted);
  if (!match) return { value: null, error: "No demo account uses that email." };
  return password === ADMIN_DEMO_PASSWORD ? { value: match.value, error: null }
    : { value: null, error: "Enter the demo password." };
}
