import { test } from "node:test";
import assert from "node:assert/strict";
import { saveDemoSession, restoreDemoSession } from "../src/demo-session.js";
import { signIn } from "../src/signin.js";
import { dataset } from "./helpers.js";

test("demo login survives reload and explicit sign-out removes it without saving passwords", () => {
  const values = new Map();
  const storage = { setItem: (key, value) => values.set(key, value), getItem: (key) => values.get(key) ?? null,
    removeItem: (key) => values.delete(key) };
  const data = dataset();
  saveDemoSession(storage, signIn(data, "admin").state);
  assert.equal(restoreDemoSession(storage, data).role, "admin");
  assert.deepEqual([...values.values()], ['"admin"']);
  saveDemoSession(storage, null);
  assert.equal(restoreDemoSession(storage, data), null);
});

test("invalid and inaccessible session storage leaves the user signed out", () => {
  const data = dataset();
  assert.equal(restoreDemoSession({ getItem: () => '"unknown"' }, data), null);
  assert.equal(restoreDemoSession({ getItem: () => "broken-json" }, data), null);
  assert.equal(restoreDemoSession({ getItem: () => { throw new Error("blocked"); } }, data), null);
});
