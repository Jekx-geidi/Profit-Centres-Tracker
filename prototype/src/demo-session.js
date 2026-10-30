// @ts-check
import { signIn } from "./signin.js";

const KEY = "profit-centres-demo-session-v1";

/** Store only a synthetic identity, never the password or financial records.
 * @param {Storage} storage @param {import('./store.js').State|null} state */
export function saveDemoSession(storage, state) {
  try {
    if (!state) storage.removeItem(KEY);
    else storage.setItem(KEY, JSON.stringify(state.role === "cost_owner" ? `cost_owner:${state.owner}` : state.role));
  } catch { /* A blocked storage area leaves the current in-memory session usable. */ }
}

/** @param {Storage} storage @param {import('./domain.js').Dataset} data */
export function restoreDemoSession(storage, data) {
  try {
    const identity = JSON.parse(storage.getItem(KEY) ?? "null");
    return typeof identity === "string" ? signIn(data, identity).state : null;
  } catch { return null; }
}
