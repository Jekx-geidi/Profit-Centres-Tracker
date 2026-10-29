// @ts-check
import { formatCents, forPeriod, totalsByCurrency } from "../domain.js";
import { html } from "../html.js";

/** Native SVG keeps charts local and compatible with the page's strict CSP.
 * Exact amounts remain BigInt; only chart coordinates use floating point.
 * @param {import('../domain.js').ExpenseLine[]} lines @param {string[]} periods
 */
export function expenseTrends(lines, periods) {
  const currencies = [...new Set(lines.map((line) => line.currency))].sort();
  if (!currencies.length) return html`<p class="empty">Not available: no lines in this view.</p>`;
  return html`<div class="expense-trends">${currencies.map((currency) => {
    const points = periods.map((period) => ({ period,
      total: totalsByCurrency(forPeriod(lines, period)).find((t) => t.currency === currency)?.cents ?? null }));
    const values = points.filter((p) => p.total !== null).map((p) => Number(p.total));
    const low = Math.min(0, ...values), high = Math.max(0, ...values);
    const range = high - low || 1;
    const y = (n) => 32 + ((high - n) / range) * 112;
    const x = (i) => points.length === 1 ? 130 : 26 + (i / (points.length - 1)) * 208;
    const latest = points[points.length - 1];
    // A missing currency/month breaks the line; it must never become zero expense.
    let connected = false;
    const path = points.map((p, i) => {
      if (p.total === null) { connected = false; return ""; }
      const command = connected ? "L" : "M";
      connected = true;
      return `${command}${x(i)},${y(Number(p.total))}`;
    }).join(" ");
    const summary = points.map((p) => `${p.period}: ${p.total === null ? "Not available" : formatCents(p.total)}`).join("; ");
    return html`<figure class="currency-trend">
      <figcaption><span class="currency-label">${currency}</span><strong>${latest.total === null ? "Not available" : formatCents(latest.total)}</strong><span class="sub">Selected month</span></figcaption>
      <svg viewBox="0 0 260 190" role="img" aria-label="${currency} monthly accounting expenses. ${summary}">
        <title>${currency} expenses by month</title>
        <line class="chart-grid" x1="26" x2="234" y1="32" y2="32" />
        <line class="chart-grid" x1="26" x2="234" y1="88" y2="88" />
        <line class="chart-baseline" x1="26" x2="234" y1="${y(0)}" y2="${y(0)}" />
        <text class="chart-axis" x="26" y="20">${formatCents(BigInt(Math.round(high)))}</text>
        <text class="chart-axis" x="26" y="157">${formatCents(BigInt(Math.round(low)))}</text>
        <path class="trend-line" d="${path}" />
        ${points.map((p, i) => html`${p.total !== null ? html`<circle class="trend-point" cx="${x(i)}" cy="${y(Number(p.total))}" r="4"><title>${p.period}: ${currency} ${formatCents(p.total)}</title></circle>` : ""}
          <text class="chart-axis" x="${x(i)}" y="181" text-anchor="middle">${monthLabel(p.period)}</text>`)}
      </svg>
      <details class="chart-values"><summary>View monthly values</summary><dl>${points.map((p) => html`<div><dt>${p.period}</dt><dd>${p.total === null ? "Not available" : formatCents(p.total)}</dd></div>`)}</dl></details>
    </figure>`;
  })}</div>`;
}

/** @param {string} period */
function monthLabel(period) {
  return new Date(`${period}-01T00:00:00Z`).toLocaleString("en-AU", { month: "short", year: "2-digit", timeZone: "UTC" });
}

/** @param {{label: string, count: number, tone: string}[]} groups */
export function reviewDonut(groups) {
  const total = groups.reduce((n, g) => n + g.count, 0);
  if (!total) return html`<p class="empty">No accounting lines to review for this month.</p>`;
  let offset = 0;
  const circles = groups.filter((g) => g.count).map((group) => {
    const length = group.count / total * 100;
    const circle = html`<circle class="donut-segment ${group.tone}" tabindex="0" role="img" aria-label="${group.label}: ${group.count}"
      data-review-count="${group.count}" data-review-label="${group.label}" cx="90" cy="90" r="66" pathLength="100"
      stroke-dasharray="${length} ${100 - length}" stroke-dashoffset="${-offset}" transform="rotate(-90 90 90)"><title>${group.label}: ${group.count}</title></circle>`;
    offset += length;
    return circle;
  });
  return html`<div class="review-chart" data-review-total="${total}"><svg class="review-donut" viewBox="0 0 180 180" role="group"
    aria-label="Cost-owner review status: ${groups.map((g) => `${g.label} ${g.count}`).join(', ')}. Total ${total} accounting lines.">
    <title>Cost-owner review status</title>${circles}<text class="donut-total" x="90" y="88" text-anchor="middle">${total}</text>
    <text class="donut-caption" x="90" y="109" text-anchor="middle">expense lines</text></svg>
    <ul class="chart-legend">${groups.filter((g) => g.count).map((g) => html`<li data-review-count="${g.count}" data-review-label="${g.label}"><span class="legend-swatch ${g.tone}" aria-hidden="true"></span><span>${g.label}</span><strong>${g.count}</strong></li>`)}</ul></div>`;
}

/** Compare counts, never monetary amounts across currencies.
 * @param {{label: string, count: number, href?: string}[]} rows @param {string} label @param {string} [tone]
 */
export function countBars(rows, label, tone = "blue") {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return html`<ul class="count-bars" aria-label="${label}">${rows.map((row) => html`<li>
    <div class="bar-label">${row.href ? html`<a href="${row.href}">${row.label}</a>` : html`<span>${row.label}</span>`}<strong>${row.count}</strong></div>
    <svg viewBox="0 0 300 8" preserveAspectRatio="none" aria-hidden="true"><rect class="bar-track" width="300" height="8" rx="4" />
      <rect class="bar-fill ${tone}" width="${row.count / max * 300}" height="8" rx="4" /></svg>
  </li>`)}</ul>`;
}

/** @param {number} value @param {number} total @param {string} label */
export function coverageMeter(value, total, label) {
  return html`<svg class="coverage-meter" viewBox="0 0 300 6" preserveAspectRatio="none" role="img" aria-label="${label}: ${value} of ${total} lines">
    <rect class="bar-track" width="300" height="6" rx="3" /><rect class="bar-fill blue" width="${total ? value / total * 300 : 0}" height="6" rx="3" /></svg>`;
}
