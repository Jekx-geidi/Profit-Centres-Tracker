import { test } from "node:test";
import assert from "node:assert/strict";
import { ADMIN_DEMO_EMAIL, ADMIN_DEMO_PASSWORD, personaForEmail, signIn } from "../src/signin.js";
import { renderShell, initials } from "../src/views/shell.js";
import { renderSignIn } from "../src/views/signin.js";
import { count, dataset } from "./helpers.js";

test("each demo identity can start a fresh session with the shared demo password", () => {
  const data = dataset();
  const admin = signIn(data, "admin");
  assert.equal(admin.error, null);
  assert.equal(admin.state.role, "admin");
  assert.deepEqual(admin.state.log, []);
  assert.equal(signIn(data, "finance").state.role, "finance");
  assert.equal(signIn(data, "cost_owner:sam.chen@example.test").state.role, "cost_owner");
  for (const identity of ["", "superuser"]) {
    assert.equal(signIn(data, identity).state, null, identity);
  }
  assert.deepEqual(personaForEmail(data, ` ${ADMIN_DEMO_EMAIL.toUpperCase()} `, ADMIN_DEMO_PASSWORD), { value: "admin", error: null });
  assert.equal(personaForEmail(data, "finance.demo@example.test", ADMIN_DEMO_PASSWORD).value, "finance");
  assert.equal(personaForEmail(data, ADMIN_DEMO_EMAIL, "wrong-password").value, null);
});

test("the sign-in page has email and password fields, no account picker, and no third-party sign-in", () => {
  const page = renderSignIn(dataset()).value;
  assert.match(page, /<input[^>]*type="password"[^>]*autocomplete="current-password"/i);
  assert.match(page, /data-action="toggle-password"[^>]*aria-label="Show password"/);
  assert.equal(count(page, "<input"), 2);
  assert.match(page, /<label for="signin-email">Work email<\/label>/);
  assert.match(page, /class="signin-card"/);
  assert.match(page, /Sign in with your demo work account/);
  assert.equal(count(page, 'data-action="sign-in-as"'), 0);
  assert.match(page, /no third-party login or server authentication/);
  const failed = renderSignIn(dataset(), { error: "Only the administrator demo account can sign in.", email: "x@y.z" }).value;
  assert.match(failed, /role="alert" id="signin-error">Only the administrator demo account can sign in\./);
});

test("the signed-in shell exposes clearly labelled demonstration impersonation", () => {
  const state = signIn(dataset(), "admin").state;
  const page = renderShell(state, { route: "dashboard", navOpen: false }, "").value;
  assert.match(page, /Impersonate role \(demo\)/);
  assert.match(page, /Administrator \(demo\)/);
  assert.match(page, /data-action="set-role"/);
});

test("the safe avatar fallback remains available", () => {
  assert.equal(initials("Administrator (demo)"), "A");
  assert.equal(initials("—"), "?");
});
