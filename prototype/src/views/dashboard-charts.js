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
    let area = "", lastX = 0;
    const path = points.map((p, i) => {
      if (p.total === null) {
        if (connected) area += ` L${lastX},${y(0)} Z`;
        connected = false;
        return "";
      }
      const command = connected ? "L" : "M";
      const coordinate = `${x(i)},${y(Number(p.total))}`;
      area += connected ? ` L${coordinate}` : ` M${x(i)},${y(0)} L${coordinate}`;
      lastX = x(i);
      connected = true;
      return `${command}${coordinate}`;
    }).join(" ");
    if (connected) area += ` L${lastX},${y(0)} Z`;
    const summary = points.map((p) => `${p.period}: ${p.total === null ? "Not available" : formatCents(p.total)}`).join("; ");
    return html`<figure class="currency-trend">
      <figcaption><span class="currency-label">${currency}</span><strong>${latest.total === null ? "Not available" : formatCents(latest.total)}</strong><span class="sub">Selected month</span></figcaption>
      <svg viewBox="0 0 260 190" role="group" aria-label="${currency} monthly accounting expenses. ${summary}">
        <title>${currency} expenses by month</title>
        <line class="chart-grid" x1="26" x2="234" y1="32" y2="32" />
        <line class="chart-grid" x1="26" x2="234" y1="88" y2="88" />
        <line class="chart-baseline" x1="26" x2="234" y1="${y(0)}" y2="${y(0)}" />
        <text class="chart-axis" x="26" y="20">${formatCents(BigInt(Math.round(high)))}</text>
        <text class="chart-axis" x="26" y="157">${formatCents(BigInt(Math.round(low)))}</text>
        <path class="trend-area" d="${area}" />
        <path class="trend-line" d="${path}" />
        ${points.map((p, i) => html`${p.total !== null ? html`<g class="trend-sample" tabindex="0" role="img" aria-label="${monthName(p.period)}: ${currency} ${formatCents(p.total)}">
          <line class="trend-guide" x1="${x(i)}" x2="${x(i)}" y1="32" y2="144" aria-hidden="true" />
          <circle class="trend-hit" cx="${x(i)}" cy="${y(Number(p.total))}" r="22" aria-hidden="true" />
          <circle class="trend-point" cx="${x(i)}" cy="${y(Number(p.total))}" r="4" aria-hidden="true" />
          <g class="trend-tooltip" transform="translate(${Math.max(12, Math.min(96, x(i) - 76))} ${y(Number(p.total)) < 76 ? y(Number(p.total)) + 18 : y(Number(p.total)) - 70})" aria-hidden="true">
            <rect width="152" height="52" rx="8" />
            <text class="trend-tooltip-month" x="12" y="19">${monthName(p.period)}</text>
            <text class="trend-tooltip-value" x="12" y="39">${currency} ${formatCents(p.total)}</text>
          </g>
        </g>` : ""}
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

/** @param {string} period */
function monthName(period) {
  return new Date(`${period}-01T00:00:00Z`).toLocaleString("en-AU", { month: "long", year: "numeric", timeZone: "UTC" });
}

/** @param {{label: string, count: number, tone: string}[]} groups */
export function reviewDonut(groups) {
  const total = groups.reduce((n, g) => n + g.count, 0);
  if (!total) return html`<p class="empty">No accounting lines to review for this month.</p>`;
  let offset = 0;
  const slices = groups.filter((g) => g.count).map((group) => {
    const length = group.count / total * 100;
    const angle = (offset + length / 2) / 100 * Math.PI * 2 - Math.PI / 2;
    const slice = { ...group, length, offset, angle, right: Math.cos(angle) >= 0, labelY: 90 + Math.sin(angle) * 94 };
    offset += length;
    return slice;
  });
  // Keep neighbouring outside labels apart, including when a small slice sits near the top.
  for (const right of [false, true]) {
    const side = slices.filter((slice) => slice.right === right).sort((a, b) => a.labelY - b.labelY);
    for (let i = side.length - 1; i >= 0; i--) {
      side[i].labelY = Math.min(side[i].labelY, i === side.length - 1 ? 174 : side[i + 1].labelY - 52);
    }
    side.forEach((slice, i) => { slice.labelY = Math.max(0, slice.labelY, i ? side[i - 1].labelY + 52 : 0); });
  }
  const circles = slices.map((group) => {
    const circle = html`<circle class="donut-segment ${group.tone}" tabindex="0" role="img" aria-label="${group.label}: ${group.count}"
      data-review-count="${group.count}" data-review-label="${group.label}" cx="90" cy="90" r="66" pathLength="100"
      stroke-dasharray="${group.length} ${100 - group.length}" stroke-dashoffset="${-group.offset}" transform="rotate(-90 90 90)"><title>${group.label}: ${group.count}</title></circle>`;
    return circle;
  });
  const labels = slices.map((group) => {
    const words = group.label.split(' ');
    const lines = [''];
    words.forEach((word) => {
      const last = lines.length - 1;
      if (lines[last] && lines[last].length + word.length + 1 > 14) lines.push(word);
      else lines[last] += `${lines[last] ? ' ' : ''}${word}`;
    });
    const elbow = group.right ? 174 : 6;
    const edge = group.right ? 188 : -8;
    return html`<g class="donut-external-label ${group.tone}" data-review-count="${group.count}" data-review-label="${group.label}" aria-hidden="true">
      <path class="donut-connector" d="M${90 + Math.cos(group.angle) * 78},${90 + Math.sin(group.angle) * 78} L${elbow},${group.labelY} H${group.right ? edge - 5 : edge + 5}" />
      <text class="donut-label-name" x="${edge}" y="${group.labelY - (lines.length - 1) * 8 - 5}" text-anchor="${group.right ? 'start' : 'end'}">${lines.map((line, i) => html`<tspan x="${edge}" dy="${i ? 16 : 0}">${line}${i < lines.length - 1 ? ' ' : ''}</tspan>`)}</text>
      <text class="donut-label-value" x="${edge}" y="${group.labelY + (lines.length - 1) * 8 + 14}" text-anchor="${group.right ? 'start' : 'end'}">${group.count} · ${Math.round(group.length)}%</text>
    </g>`;
  });
  return html`<div class="review-chart" data-review-total="${total}"><svg class="review-donut" viewBox="-110 -30 400 260" role="group"
    aria-label="Cost-owner review status: ${groups.map((g) => `${g.label} ${g.count}`).join(', ')}. Total ${total} accounting lines.">
    <title>Cost-owner review status</title>${circles}<text class="donut-total" x="90" y="88" text-anchor="middle">${total}</text>
    <text class="donut-caption" x="90" y="109" text-anchor="middle">expense lines</text>${labels}</svg></div>`;
}

/** Compare counts, never monetary amounts across currencies.
 * @param {{label: string, count: number, href?: string}[]} rows @param {string} label @param {string} [tone]
 */
export function countBars(rows, label, tone = "blue") {
  const max = Math.max(1, ...rows.map((r) => r.count));
  return html`<ul class="count-bars" aria-label="${label}">${rows.map((row) => html`<li>
    <div class="bar-label">${row.href ? html`<a href="${row.href}">${row.label}</a>` : html`<span>${row.label}</span>`}<strong>${row.count}</strong></div>
    <svg class="lollipop" viewBox="0 0 300 16" aria-hidden="true"><line class="lollipop-track" x1="6" y1="8" x2="294" y2="8" />
      <line class="lollipop-stem ${tone}" x1="6" y1="8" x2="${6 + row.count / max * 288}" y2="8" />
      <circle class="lollipop-dot ${tone}" cx="${6 + row.count / max * 288}" cy="8" r="5" /></svg>
  </li>`)}</ul>`;
}

/** @param {number} value @param {number} total @param {string} label */
export function coverageMeter(value, total, label) {
  return html`<svg class="coverage-meter" viewBox="0 0 300 6" preserveAspectRatio="none" role="img" aria-label="${label}: ${value} of ${total} lines">
    <rect class="bar-track" width="300" height="6" rx="3" /><rect class="bar-fill blue" width="${total ? value / total * 300 : 0}" height="6" rx="3" /></svg>`;
}

/** @param {number} value @param {number} total @param {string} label */
export function readinessGauge(value, total, label) {
  const percent = total ? Math.round(value / total * 100) : null;
  return html`<figure class="readiness-gauge"><svg viewBox="0 0 140 140" role="img" aria-label="${label}: ${total ? `${value} of ${total} lines, ${percent}%` : 'Not available'}">
    <circle class="gauge-track" cx="70" cy="70" r="54" />
    <circle class="gauge-fill" cx="70" cy="70" r="54" pathLength="100" stroke-dasharray="${percent ?? 0} 100" transform="rotate(-90 70 70)" />
    <text class="gauge-value" x="70" y="77" text-anchor="middle">${percent === null ? '—' : `${percent}%`}</text>
    </svg><figcaption><strong>${label}</strong><span>${value} of ${total} lines assigned</span></figcaption></figure>`;
}
