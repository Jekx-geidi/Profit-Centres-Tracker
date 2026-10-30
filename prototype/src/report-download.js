// @ts-check
import { html } from "./html.js";
import { ROLES } from "./roles.js";
import { renderReport } from "./views/report.js";
import { periodLines, statusOf } from "./views/common.js";
import { excelWorkbook } from "./xlsx.js";

/** Prevent spreadsheet formula execution in exported text. @param {unknown} value */
export function csvCell(value) {
  const text = String(value ?? "");
  const safe = /^\s*[=+@-]/.test(text) ? `'${text}` : text;
  return `"${safe.replaceAll('"', '""')}"`;
}

/** @param {import('./store.js').State} state @param {string} format */
export function buildReportDownload(state, format) {
  const role = ROLES[state.role]?.label ?? "Unknown role";
  const filename = `profit-centres-${state.period}-${state.role}`;
  if (format === "csv" || format === "xlsx") {
    const rows = [
      ['Profit Centres demonstration report', state.period, role],
      ['Synthetic data. Card and bank evidence excluded; currencies must not be combined.'],
      ['Line ID', 'Date', 'Supplier', 'Currency', 'Amount', 'Owner', 'Decision status'],
      ...periodLines(state).map((line) => [line.line_id, line.date, line.supplier, line.currency,
        line.amount, line.owner ?? 'No owner', statusOf(state, line).label]),
    ];
    if (format === 'xlsx') return { filename: `${filename}.xlsx`, type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', content: excelWorkbook(rows) };
    return { filename: `${filename}.csv`, type: 'text/csv;charset=utf-8', content: '\ufeff' + rows.map((row) => row.map(csvCell).join(',')).join('\r\n') };
  }
  if (format !== 'html') throw new Error('Unsupported report format');
  const content = html`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Profit Centres report · ${state.period}</title><style>
    body{font:15px/1.6 system-ui,sans-serif;color:#16324a;max-width:1100px;margin:40px auto;padding:0 24px}h1{border-bottom:3px solid #faa95b;padding-bottom:16px}h2{font-size:20px;margin-top:28px}table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;border:1px solid #d6e1e9;padding:9px;overflow-wrap:anywhere}th{background:#edf4f8}.table-wrap{overflow:auto}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:20px}.card{padding:18px;border:1px solid #d6e1e9;border-radius:8px}a{color:inherit;text-decoration:none}.pill{font-weight:600}.sub,.note{color:#53687a}@media print{body{margin:0;max-width:none}.grid{display:block}section,.card{break-inside:avoid}a{color:#16324a}}
    </style></head><body>
    <h1>Profit Centres report · ${state.period}</h1><p>Prepared for ${role}. Generated ${new Date().toISOString()}.</p>
    <p>Demonstration only. Synthetic data; includes simulated actions visible to this role. Currencies are reported separately. Card and bank activity is evidence, never accounting expense.</p>
    ${renderReport(state, false)}</body></html>`;
  return { filename: `${filename}.html`, type: 'text/html;charset=utf-8', content: content.value };
}
