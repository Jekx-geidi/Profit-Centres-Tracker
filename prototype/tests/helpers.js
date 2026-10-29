// Shared test helpers: the committed synthetic dataset and a state built from it.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { initialState, setOwner, setRole } from "../src/store.js";

export const ROOT = fileURLToPath(new URL("..", import.meta.url));

/** A fresh deep copy each call, so tests cannot leak changes into each other. */
export function dataset() {
  return JSON.parse(readFileSync(new URL("../data/synthetic.json", import.meta.url), "utf-8"));
}

/** @param {string} role @param {string} [owner] */
export function stateAs(role, owner, data = dataset()) {
  let s = setRole(initialState(data), role).state;
  if (owner) s = setOwner(s, owner).state;
  return s;
}

export const AT = "2026-11-05T09:00:00.000Z";
export const SAM = "sam.chen@example.test";
export const ALEX = "alex.rivera@example.test";
export const count = (text, needle) => text.split(needle).length - 1;
