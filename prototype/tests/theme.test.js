import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL('../src/theme.js', import.meta.url), 'utf8');

function setup({ saved = null, systemDark = false, blocked = false } = {}) {
  const documentEvents = {}, windowEvents = {}, mediaEvents = {}, attributes = {}, writes = [];
  const root = { dataset: {} };
  class Element { closest(selector) { return selector === '[data-action="toggle-theme"]' ? this : null; } }
  const system = { matches: systemDark, addEventListener: (type, fn) => { mediaEvents[type] = fn; } };
  const button = { setAttribute: (name, value) => { attributes[name] = value; } };
  const document = { documentElement: root, querySelector: () => button, addEventListener: (type, fn) => { documentEvents[type] = fn; } };
  const window = {
    matchMedia: () => system,
    localStorage: {
      getItem(key) { assert.equal(key, 'profit-centres-theme'); if (blocked) throw Error('Blocked'); return saved; },
      setItem(key, value) { if (blocked) throw Error('Blocked'); writes.push([key, value]); },
    },
    addEventListener: (type, fn) => { windowEvents[type] = fn; },
  };
  runInNewContext(source, { window, document, Element });
  return { root, attributes, writes, system, windowEvents, mediaEvents, toggle: () => documentEvents.click({ target: new Element() }) };
}

test('theme follows the system until a user chooses and persists only a display preference', () => {
  const s = setup({ systemDark: true });
  assert.equal(s.root.dataset.theme, 'dark');
  s.system.matches = false;
  s.mediaEvents.change();
  assert.equal(s.root.dataset.theme, 'light');
  s.toggle();
  assert.equal(s.root.dataset.theme, 'dark');
  assert.equal(s.attributes['aria-pressed'], 'true');
  assert.equal(s.attributes.title, 'Switch to light mode');
  assert.deepEqual(s.writes, [['profit-centres-theme', 'dark']]);
  s.mediaEvents.change();
  assert.equal(s.root.dataset.theme, 'dark');
});

test('saved preference overrides the system, and invalid stored values are ignored', () => {
  assert.equal(setup({ saved: 'light', systemDark: true }).root.dataset.theme, 'light');
  assert.equal(setup({ saved: 'dark' }).root.dataset.theme, 'dark');
  assert.equal(setup({ saved: '<script>', systemDark: true }).root.dataset.theme, 'dark');
});

test('theme stays usable when browser storage is unavailable', () => {
  const s = setup({ blocked: true });
  s.toggle();
  assert.equal(s.root.dataset.theme, 'dark');
  s.toggle();
  assert.equal(s.root.dataset.theme, 'light');
});

test('theme syncs across tabs without accepting unrelated storage values', () => {
  const s = setup();
  s.windowEvents.storage({ key: 'other', newValue: 'dark' });
  assert.equal(s.root.dataset.theme, 'light');
  s.windowEvents.storage({ key: 'profit-centres-theme', newValue: 'dark' });
  assert.equal(s.root.dataset.theme, 'dark');
  s.windowEvents.storage({ key: 'profit-centres-theme', newValue: null });
  assert.equal(s.root.dataset.theme, 'light');
});
