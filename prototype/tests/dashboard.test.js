import { test } from "node:test";
import assert from "node:assert/strict";
import { renderDashboard } from "../src/views/dashboard.js";
import { expenseTrends } from "../src/views/dashboard-charts.js";
import { SAM, dataset, stateAs } from "./helpers.js";

test("dashboard charts use deduplicated accounting totals, retain credits and keep currencies separate", () => {
  const html = renderDashboard(stateAs("finance")).value;
  assert.match(html, /AUD monthly accounting expenses\. 2026-08: 2,223\.00; 2026-09: 4,600\.00; 2026-10: 2,337\.00/);
  assert.match(html, /PHP monthly accounting expenses\. 2026-08: 42,000\.00; 2026-09: 60,000\.00; 2026-10: 42,000\.00/);
  assert.match(html, /USD monthly accounting expenses\. 2026-08: 2,350\.00; 2026-09: 2,500\.00; 2026-10: 2,650\.00/);
  assert.match(html, /Approved 2, Covered by rule 2, Awaiting decision 6/);
  assert.match(html, /Total 11 accounting lines/);
});

test("dashboard charts respect the reporting period and decision visibility", () => {
  const state = stateAs("cost_owner", SAM);
  const visible = renderDashboard(state).value;
  assert.match(visible, /Not visible to your role/);
  assert.doesNotMatch(visible, /Approved 2/);
  assert.match(visible, /Not available to your role: card and bank evidence/);
  const earlier = renderDashboard({ ...state, period: "2026-08" }).value;
  assert.doesNotMatch(earlier, /2026-09:|2026-10:/);
});

test("missing chart data is unavailable and gaps are not drawn as zero", () => {
  const data = dataset();
  const sample = data.lines[0];
  const html = expenseTrends([
    { ...sample, period: "2026-08", currency: "AUD", amount: "-10.00" },
    { ...sample, period: "2026-10", currency: "AUD", amount: "0.00" },
  ], ["2026-08", "2026-09", "2026-10"]).value;
  assert.match(html, /2026-08: -10\.00; 2026-09: Not available; 2026-10: 0\.00/);
  const path = /class="trend-line" d="([^"]+)"/.exec(html)[1];
  assert.equal((path.match(/M/g) || []).length, 2);
  assert.doesNotMatch(path, /L|NaN|Infinity/);
  const area = /class="trend-area" d="([^"]+)"/.exec(html)?.[1];
  assert.ok(area, "Expense trends include a shaded area");
  assert.equal((area.match(/M/g) || []).length, 2, "Missing months also break the shaded area");
  assert.equal((area.match(/Z/g) || []).length, 2, "Each available run closes to its own baseline");
  assert.doesNotMatch(area, /NaN|Infinity/);
  data.runs = [];
  const empty = renderDashboard(stateAs("finance", undefined, data)).value;
  assert.match(empty, /No accounting lines to review for this month/);
  assert.doesNotMatch(empty, /class="trend-line"|class="donut-segment/);
});

test("exception chart links select the correct queue tab and resolved items leave the chart", () => {
  const state = stateAs("finance");
  assert.match(renderDashboard(state).value, /href="#\/exceptions\?tab=revenue">Incomplete revenue evidence<\/a><strong>5<\/strong>/);
  state.exceptions = state.exceptions.map((x) => ({ ...x, status: "resolved" }));
  const html = renderDashboard(state).value;
  assert.match(html, /No open exceptions in the queue/);
  assert.doesNotMatch(html, /class="count-bars"/);
});
