import { test } from "node:test";
import assert from "node:assert/strict";
import { approvalStatus, cents, completeness, coverage, forPeriod, formatCents, ledger, presentValue, totalsByCurrency } from "../src/domain.js";
import { dataset } from "./helpers.js";

test("money is exact integer cents", () => {
  assert.equal(cents("1250.00"), 125000n);
  assert.equal(cents("-30.05"), -3005n);
  assert.equal(formatCents(123456789n), "1,234,567.89");
  assert.equal(formatCents(-5n), "-0.05");
  assert.equal(formatCents(cents("0.10") + cents("0.20")), "0.30"); // no floating-point drift
  for (const bad of ["12.5", "1e3", "1,200.00", "abc", "10"]) assert.throws(() => cents(bad), /two-decimal/);
});

test("totals stay per currency and match the Python engine", () => {
  const d = dataset();
  const october = forPeriod(ledger(d.lines, d.runs), "2026-10");
  const totals = totalsByCurrency(october).map((t) => [t.currency, formatCents(t.cents), t.count]);
  // Expected values computed independently by the Python engine with Decimal.
  assert.deepEqual(totals, [["AUD", "2,337.00", 8], ["PHP", "42,000.00", 1], ["USD", "2,650.00", 2]]);
  assert.equal(new Set(totalsByCurrency(october).map((t) => t.currency)).size, 3); // never one blended total
});

test("an accounting line is counted once however often it was imported", () => {
  const d = dataset();
  const october = d.lines.filter((l) => l.period === "2026-10");
  const runs = d.runs.filter((r) => r.period === "2026-10");
  assert.equal(runs.filter((r) => r.status === "succeeded").length, 2); // the month was imported twice
  assert.equal(ledger(october, runs).length, october.length);
  const doubled = [...october, ...october.map((l) => ({ ...l }))];
  assert.equal(ledger(doubled, runs).length, october.length);
  assert.equal(totalsByCurrency(ledger(doubled, runs)).find((t) => t.currency === "AUD").cents, cents("2337.00"));
});

test("lines only from failed runs are not in the ledger", () => {
  const d = dataset();
  const failedOnly = [{ ...d.runs[2], line_ids: [d.lines[0].line_id] }];
  assert.equal(failedOnly[0].status, "failed");
  assert.equal(ledger(d.lines, failedOnly).length, 0);
});

test("card activity is never part of accounting totals", () => {
  const d = dataset();
  const ids = new Set(ledger(d.lines, d.runs).map((l) => l.line_id));
  assert.ok(d.card.length > 0);
  for (const t of d.card) assert.ok(!ids.has(t.key) && !ids.has(t.wise_reference));
});

test("approval status follows the latest decision and the viewer's visibility", () => {
  const d = dataset();
  const owned = d.lines.find((l) => l.owner === "morgan.diaz@example.test" && l.period === "2026-09" && l.supplier === "Vertex Analytics");
  const all = { seesAllDecisions: true, actor: "finance.demo@example.test" };
  assert.equal(approvalStatus(owned, d.decisions, all).key, "approved"); // queried, then approved later
  assert.equal(approvalStatus(owned, d.decisions, { seesAllDecisions: false, actor: "sam.chen@example.test" }).key, "hidden");
  assert.equal(approvalStatus(owned, d.decisions, { seesAllDecisions: false, actor: "morgan.diaz@example.test" }).key, "approved");
  const unowned = d.lines.find((l) => !l.owner);
  assert.equal(approvalStatus(unowned, d.decisions, all).key, "no_owner");
  const covered = d.lines.find((l) => l.rule && l.period === "2026-10");
  assert.equal(approvalStatus(covered, d.decisions, all).label, `Covered by rule ${covered.rule}`);
});

test("unavailable, unknown and zero are three different things", () => {
  assert.deepEqual(presentValue({ available: false }), { kind: "unavailable", text: "Not available" });
  assert.deepEqual(presentValue({ unknown: true }), { kind: "unknown", text: "Unknown" });
  assert.deepEqual(presentValue({ amount: "0.00" }), { kind: "value", text: "0.00" });
});

test("completeness warnings say what is missing", () => {
  const d = dataset();
  const october = forPeriod(ledger(d.lines, d.runs), "2026-10");
  const w = completeness(d, "2026-10", october).join(" ");
  assert.match(w, /1 failed import attempt/);
  assert.match(w, /2 successful imports cover 2026-10; each line is still counted once/);
  assert.match(w, /no accountable owner/);
  assert.match(w, /never added to expense totals/);
  const empty = completeness({ ...d, runs: [] }, "2026-07", []).join(" ");
  assert.match(empty, /No import run is recorded for 2026-07/);
  assert.deepEqual(coverage([]), { total: 0, owned: 0, centred: 0 });
});
