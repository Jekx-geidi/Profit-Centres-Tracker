import { test } from "node:test";
import assert from "node:assert/strict";
import { exceptionAction, proposeMapping, recordDecision, setPeriod, setRole } from "../src/store.js";
import { AT, SAM, stateAs } from "./helpers.js";

const samLine = (s) => s.data.lines.find((l) => l.owner === SAM && l.period === "2026-10");

test("an owner records decisions on their own lines, as appended demo history", () => {
  const s = stateAs("cost_owner", SAM);
  const line = samLine(s);
  const before = s.decisions.length;
  const approved = recordDecision(s, { lineId: line.line_id, decision: "approved", at: AT });
  assert.equal(approved.error, null);
  assert.equal(approved.state.decisions.length, before + 1);
  assert.equal(s.decisions.length, before); // the previous state is untouched
  const last = approved.state.decisions.at(-1);
  assert.deepEqual([last.owner, last.decision, last.demo, last.channel], [SAM, "approved", true, "prototype demo"]);
  const changed = recordDecision(approved.state, { lineId: line.line_id, decision: "queried", note: "Need the invoice", at: "2026-11-06T00:00:00Z" });
  assert.equal(changed.state.decisions.length, before + 2); // a changed mind is a new row, never an edit
  assert.equal(changed.state.log.length, 2);
});

test("rejecting or querying needs a note", () => {
  const s = stateAs("cost_owner", SAM);
  for (const decision of ["rejected", "queried"]) {
    assert.match(recordDecision(s, { lineId: samLine(s).line_id, decision, note: "  ", at: AT }).error, /needs a note/);
  }
});

test("nobody else can decide an owner's line", () => {
  const owner = stateAs("cost_owner", SAM);
  const alexLine = owner.data.lines.find((l) => l.owner === "alex.rivera@example.test");
  assert.match(recordDecision(owner, { lineId: alexLine.line_id, decision: "approved", at: AT }).error, /accountable owner/);
  for (const role of ["finance", "reviewer", "payment_approver", "admin"]) {
    const s = stateAs(role);
    assert.match(recordDecision(s, { lineId: samLine(s).line_id, decision: "approved", at: AT }).error, /Only a cost owner/);
  }
  assert.match(recordDecision(owner, { lineId: samLine(owner).line_id, decision: "auto-approved-by-rule", at: AT }).error, /Unknown decision/);
});

test("Finance works an exception: assign, review, resolve once", () => {
  const s = stateAs("finance");
  const id = s.exceptions[0].id;
  const assigned = exceptionAction(s, { id, action: "assign", assignee: SAM, at: AT });
  assert.equal(assigned.state.exceptions[0].status, "in_review");
  assert.equal(assigned.state.exceptions[0].assignee, SAM);
  assert.match(exceptionAction(assigned.state, { id, action: "resolve", note: "", at: AT }).error, /needs a note/);
  const resolved = exceptionAction(assigned.state, { id, action: "resolve", note: "Owner confirmed", at: AT });
  assert.equal(resolved.state.exceptions[0].status, "resolved");
  assert.equal(resolved.state.exceptions[0].history.length, 2);
  for (const action of ["assign", "review", "resolve"]) {
    assert.match(exceptionAction(resolved.state, { id, action, assignee: SAM, note: "x", at: AT }).error, /cannot be/);
  }
  assert.equal(s.exceptions[0].status, "open"); // unchanged input
});

test("only Finance works exceptions in the prototype", () => {
  for (const role of ["cost_owner", "reviewer", "payment_approver", "admin"]) {
    const s = stateAs(role, role === "cost_owner" ? SAM : undefined);
    assert.match(exceptionAction(s, { id: s.exceptions[0].id, action: "review", at: AT }).error, /Only Finance/);
  }
});

test("a mapping is proposed beside Fiscus, never imposed on it", () => {
  const s = stateAs("finance");
  const units = [...s.data.fiscus_business_units];
  const ok = proposeMapping(s, { businessUnit: "Finance", centre: "CC-DEMO-FIN", effectiveFrom: "2026-10-01", at: AT });
  assert.equal(ok.error, null);
  assert.equal(ok.state.proposals[0].status, "proposed");
  assert.deepEqual(ok.state.data.fiscus_business_units, units);
  assert.deepEqual(ok.state.data.mappings, s.data.mappings);
  assert.match(proposeMapping(s, { businessUnit: "Unknown", centre: "CC-DEMO-X", effectiveFrom: "2026-10-01", at: AT }).error, /never mapped/);
  assert.match(proposeMapping(s, { businessUnit: "Legal", centre: "CC-DEMO-X", effectiveFrom: "2026-10-01", at: AT }).error, /not one of Fiscus/);
  assert.match(proposeMapping(s, { businessUnit: "Finance", centre: "finance", effectiveFrom: "2026-10-01", at: AT }).error, /cost-centre code/);
  assert.match(proposeMapping(stateAs("reviewer"), { businessUnit: "Finance", centre: "CC-DEMO-X", effectiveFrom: "2026-10-01", at: AT }).error, /Only Finance/);
});

test("context changes are validated", () => {
  const s = stateAs("finance");
  assert.match(setPeriod(s, "2027-01").error, /No data/);
  assert.match(setRole(s, "superuser").error, /Unknown role/);
});
