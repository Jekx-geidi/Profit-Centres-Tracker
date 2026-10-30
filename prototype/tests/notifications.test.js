import { test } from "node:test";
import assert from "node:assert/strict";
import { activityFor, attentionFor, notificationsFor } from "../src/notifications.js";
import { exceptionAction, recordDecision } from "../src/store.js";
import { periodLines, statusOf } from "../src/views/common.js";
import { renderShell } from "../src/views/shell.js";
import { AT, SAM, count, stateAs } from "./helpers.js";

const find = (items, prefix) => items.find((n) => n.id.startsWith(prefix));

test("a cost owner is told how many of their lines await a decision, and it updates", () => {
  const s = stateAs("cost_owner", SAM);
  const awaiting = periodLines(s).filter((l) => l.owner === SAM && statusOf(s, l).key === "awaiting");
  assert.ok(awaiting.length > 0, "the synthetic data gives sam something to decide");
  const before = find(attentionFor(s), "own-awaiting:");
  assert.match(before.title, new RegExp(`^${awaiting.length} lines? awaits? your decision$`));
  assert.equal(before.href, "#/review");
  const after = recordDecision(s, { lineId: awaiting[0].line_id, decision: "approved", at: AT }).state;
  const now = find(attentionFor(after), "own-awaiting:");
  if (awaiting.length === 1) assert.equal(now, undefined);
  else assert.notEqual(now.id, before.id);  // a new count is a new notification
  assert.equal(find(attentionFor(s), "exceptions:"), undefined, "owners get no Finance work queue");
});

test("Finance sees the exception queue and the demo activity; resolving updates both", () => {
  const s = stateAs("finance");
  const open = s.exceptions.filter((x) => x.status !== "resolved").length;
  const queue = find(attentionFor(s), "exceptions:");
  assert.ok(queue.title.startsWith(`${open} open exception`));
  assert.equal(queue.href, "#/exceptions");
  assert.deepEqual(activityFor(s), []);
  const id = s.exceptions[0].id;
  const after = exceptionAction(s, { id, action: "resolve", note: "Synthetic check", at: AT }).state;
  assert.ok(find(attentionFor(after), "exceptions:").title.startsWith(`${open - 1} open exception`));
  const [latest] = activityFor(after);
  assert.equal(latest.title, `resolve ${id}`);
  assert.equal(latest.demo, true);
});

test("each role is told only what it may act on or read", () => {
  const reviewer = stateAs("reviewer");
  assert.ok(find(attentionFor(reviewer), "all-awaiting:"));
  assert.equal(find(attentionFor(reviewer), "exceptions:"), undefined);
  assert.deepEqual(activityFor(recordDecision(stateAs("cost_owner", SAM), { lineId: "x", decision: "approved", at: AT }).state), []);
  assert.deepEqual(notificationsFor(stateAs("payment_approver")), []);
});

test("the bell shows an unread count, and the panel is a labelled, hidden-until-opened region", () => {
  const s = stateAs("finance");
  const items = notificationsFor(s);
  const closed = renderShell(s, { route: "dashboard", navOpen: false }, "").value;
  assert.match(closed, new RegExp(`class="notify-toggle"[^>]*aria-expanded="false"[^>]*aria-controls="notifications-panel"[^>]*aria-label="Notifications, ${items.length} new"`));
  assert.match(closed, /<span class="notify-badge" aria-hidden="true">\d+<\/span>/);
  assert.match(closed, /<section id="notifications-panel" class="notifications" aria-labelledby="notifications-heading" hidden>/);
  const seen = new Set(items.map((n) => n.id));
  const open = renderShell(s, { route: "dashboard", navOpen: false, notificationsOpen: true, seenNotifications: seen,
    newNotifications: seen }, "").value;
  assert.match(open, /aria-expanded="true"[^>]*aria-label="Notifications"/);
  assert.doesNotMatch(open, /notify-badge/);
  assert.doesNotMatch(open, /aria-labelledby="notifications-heading" hidden/);
  assert.equal(count(open, 'data-action="open-notification"'), items.length);
  assert.match(open, /href="#\/exceptions" data-action="open-notification"/);
  assert.match(open, /nothing is emailed or sent/);
  const quiet = renderShell(stateAs("payment_approver"), { route: "dashboard", navOpen: false, notificationsOpen: true }, "").value;
  assert.match(quiet, /You&#39;re all caught up\.|You're all caught up\./);
});
