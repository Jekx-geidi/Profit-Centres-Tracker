import { test } from "node:test";
import assert from "node:assert/strict";
import { renderShell } from "../src/views/shell.js";
import { ALEX, SAM, stateAs } from "./helpers.js";

const shell = (state, route = "dashboard") => renderShell(state, { route, navOpen: false }, "").value;

test("the dashboard greets the current person, including after switching owners", () => {
  assert.match(shell(stateAs("cost_owner", SAM)), /<h1>Welcome back, Sam\.<\/h1>/);
  assert.match(shell(stateAs("cost_owner", ALEX)), /<h1>Welcome back, Alex\.<\/h1>/);
  assert.match(shell(stateAs("finance")), /<h1>Welcome back, Finance\.<\/h1>/);
  assert.doesNotMatch(shell(stateAs("finance"), "register"), /Welcome back/);
});

test("greetings use escaped display names and a friendly fallback without exposing an email", () => {
  const state = stateAs("cost_owner", SAM);
  state.data.people[SAM] = "<script>alert(1)</script>";
  assert.match(shell(state), /Welcome back, &lt;script&gt;alert\(1\)&lt;\/script&gt;\./);
  delete state.data.people[SAM];
  assert.match(shell(state), /<h1>Welcome back, there\.<\/h1>/);
});
