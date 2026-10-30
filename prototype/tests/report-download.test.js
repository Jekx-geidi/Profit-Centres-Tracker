import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildReportDownload, csvCell } from '../src/report-download.js';
import { stateAs } from './helpers.js';

test('every role can download reports while evidence stays Finance-only', () => {
  for (const role of ['finance', 'cost_owner', 'reviewer', 'payment_approver', 'admin']) {
    const state = stateAs(role, role === 'cost_owner' ? 'sam.chen@example.test' : undefined);
    const report = buildReportDownload(state, 'html');
    assert.ok(report.filename.endsWith('.html'));
    assert.match(report.content, /Demonstration only/);
    assert.doesNotMatch(report.content, /data-action="download-report"/);
    if (role !== 'finance') assert.doesNotMatch(report.content, /Card spend this month, as evidence only/);
    const csv = buildReportDownload(state, 'csv');
    assert.match(csv.content, /Currency/);
    assert.match(csv.content, /Decision status/);
    assert.ok(csv.filename.includes(state.period));
  }
});

test('CSV escapes quotes and blocks formula injection', () => {
  assert.equal(csvCell('a,"b"'), '"a,""b"""');
  assert.equal(csvCell('=1+1'), '"\'=1+1"');
  assert.equal(csvCell(' @SUM(A1)'), '"\' @SUM(A1)"');
});
