// @ts-check
import { html } from "../html.js";

const NAMES = new Set(["widget-2", "bill-list", "checklist", "danger-triangle", "buildings-2", "chart-square", "wallet-money", "hamburger-menu", "user-check-rounded", "moon", "sun-2", "bell", "logout-2"]);

/** Solar Linear, 24px / 1.5px single-colour strokes. Visible text supplies the accessible name.
 * @param {string} name
 */
export function icon(name) {
  if (!NAMES.has(name)) throw new Error(`Unknown Solar icon: ${name}`);
  return html`<svg class="solar-icon" width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true" focusable="false"><use href="assets/icons/solar-linear.svg#${name}"></use></svg>`;
}
