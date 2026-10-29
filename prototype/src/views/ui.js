// @ts-check
/** Small shared view pieces. Everything returns Safe HTML built with the escaping `html` tag. */

import { html } from "../html.js";
import { formatCents, totalsByCurrency } from "../domain.js";

/** @param {string} text @param {string} tone good|warn|bad|info|neutral */
export const pill = (text, tone = "neutral") => html`<span class="pill ${tone}">${text}</span>`;

export const demoTag = () => html`<span class="pill demo" title="Simulated in this browser tab only">Demo</span>`;

/** @param {string} currency @param {string} amount */
export const money = (currency, amount) => html`<span class="money"><span class="cur">${currency}</span> ${amount}</span>`;

/** Totals per currency, never added together. @param {{amount: string, currency: string}[]} rows */
export function currencyTotals(rows, emptyText = "Not available: no lines in this view") {
  const totals = totalsByCurrency(rows);
  if (!totals.length) return html`<p class="na">${emptyText}</p>`;
  return html`<ul class="totals">${totals.map((t) => html`<li>${money(t.currency, formatCents(t.cents))}
    <span class="sub">${t.count} line${t.count === 1 ? "" : "s"}</span></li>`)}</ul>`;
}

/** @param {string} title @param {any} body @param {string} [id] */
export const card = (title, body, id = "") => html`<section class="card" ${id ? html`aria-labelledby="${id}"` : ""}>
  <h3 ${id ? html`id="${id}"` : ""}>${title}</h3>${body}</section>`;

/**
 * An accessible table. Header cells may carry {label, sort} to become sort buttons.
 * @param {string} caption @param {(string|{label: string, sort?: string, dir?: string, num?: boolean})[]} headers
 * @param {any[][]} rows @param {string} empty
 */
export function table(caption, headers, rows, empty = "Nothing to show.") {
  if (!rows.length) return html`<p class="empty" role="status">${empty}</p>`;
  const head = headers.map((h) => {
    const cell = typeof h === "string" ? { label: h } : h;
    const cls = cell.num ? "num" : "";
    if (!cell.sort) return html`<th scope="col" class="${cls}">${cell.label}</th>`;
    const aria = cell.dir === "asc" ? "ascending" : cell.dir === "desc" ? "descending" : "none";
    return html`<th scope="col" class="${cls}" aria-sort="${aria}"><button type="button" class="sort" data-action="sort"
      data-sort="${cell.sort}">${cell.label}<span aria-hidden="true">${cell.dir === "asc" ? " ▲" : cell.dir === "desc" ? " ▼" : ""}</span></button></th>`;
  });
  const numeric = headers.map((h) => typeof h !== "string" && h.num);
  return html`<div class="table-wrap" role="region" aria-label="${caption}" tabindex="0"><table>
    <caption>${caption}</caption><thead><tr>${head}</tr></thead>
    <tbody>${rows.map((r) => html`<tr>${r.map((c, i) => html`<td class="${numeric[i] ? "num" : ""}">${c}</td>`)}</tr>`)}</tbody>
  </table></div>`;
}

/** @param {string} heading @param {any} body */
export const notice = (heading, body, tone = "info") => html`<div class="notice ${tone}" role="note"><strong>${heading}</strong> ${body}</div>`;

/** @param {Record<string, string>} people @param {string|null|undefined} upn */
export const person = (people, upn) => (upn ? people[upn] ?? upn : "—");
