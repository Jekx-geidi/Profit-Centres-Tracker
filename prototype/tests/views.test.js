import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { can, CAPABILITY_NAMES, ROLES, UNRESOLVED } from "../src/roles.js";
import { renderDashboard } from "../src/views/dashboard.js";
import { EXCEPTION_VIEWS, renderExceptions } from "../src/views/exceptions.js";
import { renderMappings } from "../src/views/mappings.js";
import { DEFAULT_REGISTER, PAGE_SIZE, registerRows, renderRegister } from "../src/views/register.js";
import { renderEvidence, renderReport } from "../src/views/report.js";
import { renderReview } from "../src/views/review.js";
import { ROUTES, renderShell } from "../src/views/shell.js";
import { ALEX, ROOT, SAM, count, dataset, stateAs } from "./helpers.js";

const shell = (s, route = "dashboard", navOpen = false, content = "") => renderShell(s, { route, navOpen }, content).value;
const ALL_ROLES = Object.keys(ROLES);

// --- role-specific visibility ---

test("the role matrix matches DATABASE.md §11 for what the prototype shows", () => {
  const expected = {
    read_all_decisions: ["finance", "reviewer", "admin"], decide_own_lines: ["cost_owner"],
    read_card_and_bank_evidence: ["finance"], manage_exceptions: ["finance"], read_payment_decisions: ["finance", "payment_approver", "admin"],
  };
  for (const [cap, roles] of Object.entries(expected)) assert.deepEqual(ALL_ROLES.filter((r) => can(r, cap)), roles, cap);
  assert.ok(CAPABILITY_NAMES.length >= 8 && UNRESOLVED.length >= 5);
  assert.equal(can("finance", "no_such_capability"), false);
});

test("card and bank evidence is shown to Finance only", () => {
  for (const role of ALL_ROLES) {
    const s = stateAs(role, role === "cost_owner" ? SAM : undefined);
    const html = renderRegister(s, DEFAULT_REGISTER).value;
    if (role === "finance") assert.match(html, /Fiscus card rows, 2026-10/);
    else { assert.doesNotMatch(html, /W-5001/); assert.match(html, /Not available to your role/); }
  }
});

test("decision buttons appear only for a cost owner, only on their own lines", () => {
  const owner = stateAs("cost_owner", SAM);
  const html = renderReview(owner).value;
  const mine = owner.data.lines.filter((l) => l.owner === SAM && l.period === "2026-10");
  assert.equal(count(html, 'data-action="decide"'), mine.length * 3);
  for (const l of owner.data.lines.filter((l) => l.owner !== SAM)) assert.doesNotMatch(html, new RegExp(`data-line="${l.line_id}"`));
  for (const role of ["finance", "reviewer", "payment_approver", "admin"]) {
    assert.equal(count(renderReview(stateAs(role)).value, 'data-action="decide"'), 0, role);
  }
});

test("other owners' decisions read as not visible, never as awaiting", () => {
  const s = stateAs("cost_owner", SAM);
  const html = renderRegister(s, { ...DEFAULT_REGISTER, owner: ALEX }).value;
  assert.match(html, /<span class="pill neutral">Not visible to your role<\/span>/);
  assert.doesNotMatch(html, /<span class="pill [a-z]+">Awaiting decision<\/span>/); // the filter's option text is not a status
});

test("exception actions appear for Finance only", () => {
  const finance = renderExceptions(stateAs("finance"), "ownership").value;
  assert.ok(count(finance, 'data-op="resolve"') > 0);
  for (const role of ["reviewer", "payment_approver", "admin"]) {
    assert.equal(count(renderExceptions(stateAs(role), "ownership").value, 'data-op="resolve"'), 0, role);
  }
});

test("payment approval is not performed anywhere in the prototype", () => {
  for (const role of ALL_ROLES) {
    const s = stateAs(role, role === "cost_owner" ? SAM : undefined);
    for (const html of [renderDashboard(s), renderReview(s), renderReport(s)].map((h) => h.value)) {
      assert.doesNotMatch(html, /data-action="(pay|approve-payment)"/);
    }
  }
});

// --- workflows and data ---

test("register filters, sorts and pages", () => {
  const s = stateAs("finance");
  const all = registerRows(s, DEFAULT_REGISTER);
  assert.equal(all.total, 11);
  assert.equal(all.rows.length, PAGE_SIZE);
  assert.equal(registerRows(s, { ...DEFAULT_REGISTER, page: 2 }).rows.length, 11 - PAGE_SIZE);
  assert.equal(registerRows(s, { ...DEFAULT_REGISTER, page: 99 }).page, 2);
  assert.ok(registerRows(s, { ...DEFAULT_REGISTER, q: "lumen" }).rows.every((r) => r.line.supplier === "Lumen Licences"));
  assert.ok(registerRows(s, { ...DEFAULT_REGISTER, owner: "(none)" }).rows.every((r) => !r.line.owner));
  const byAmount = registerRows(s, { ...DEFAULT_REGISTER, sort: "amount", dir: "desc", page: 1 }).rows.map((r) => r.line);
  assert.equal(byAmount[0].currency, "USD"); // sorted within currency, never across a blended total
  assert.equal(registerRows(s, { ...DEFAULT_REGISTER, q: "nothing-matches" }).total, 0);
  assert.match(renderRegister(s, { ...DEFAULT_REGISTER, q: "nothing-matches" }).value, /No accounting lines match/);
});

test("every exception view is present and the duplicate view lists collapsed duplicates", () => {
  const s = stateAs("finance");
  const html = renderExceptions(s, "duplicates").value;
  for (const [, label] of EXCEPTION_VIEWS) assert.match(html, new RegExp(label));
  assert.match(html, /identical row in two exports/);
  for (const [key, , filter] of EXCEPTION_VIEWS) {
    if (filter) assert.ok(s.exceptions.some(filter), `no synthetic example for ${key}`);
  }
});

test("missing data says so instead of showing zero", () => {
  const data = dataset();
  data.runs = [];
  const s = stateAs("finance", undefined, data);
  const dash = renderDashboard(s).value;
  assert.match(dash, /No import run is recorded for 2026-10/);
  assert.match(dash, /Not available: no lines in this view/);
  assert.match(renderReview(stateAs("cost_owner", SAM, data)).value, /You have no lines dated in 2026-10/);
  assert.match(renderMappings(stateAs("reviewer")).value, /Not available to your role/);
});

test("evidence shows payment matches to Finance only and never as a second expense", () => {
  const data = dataset();
  const matched = data.bank.find((b) => b.ledger_line_ids.length).ledger_line_ids[0];
  assert.match(renderEvidence(stateAs("finance"), matched).value, /evidence, not a second expense/);
  assert.match(renderEvidence(stateAs("reviewer"), matched).value, /Not available to your role/);
});

test("user-controlled text is escaped", () => {
  const data = dataset();
  data.lines.find((l) => l.period === "2026-10").supplier = `<img src=x onerror="alert(1)">`;
  const html = renderRegister(stateAs("finance", undefined, data), DEFAULT_REGISTER).value;
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;/);
});

// --- navigation and accessibility ---

test("navigation is responsive and states the current page", () => {
  const s = stateAs("finance");
  const closed = shell(s, "register");
  assert.match(closed, /class="menu-toggle"[^>]*aria-expanded="false"[^>]*aria-controls="main-nav"/);
  assert.match(closed, /<ul id="main-nav" class="">/);
  assert.match(closed, /<a href="#\/register"\s+aria-current="page"><svg[^>]+aria-hidden="true"[\s\S]*?<span class="nav-label">Expense register<\/span><\/a>/);
  assert.equal(count(closed, 'aria-current="page"'), 1);
  const open = shell(s, "register", true);
  assert.match(open, /aria-expanded="true"/);
  assert.match(open, /<ul id="main-nav" class="open">/);
  assert.equal(ROUTES.length, 6);
  const css = readFileSync(join(ROOT, "styles.css"), "utf-8");
  assert.match(css, /@media \(max-width: 900px\)[\s\S]*\.menu-toggle \{ display: inline-block/);
});

test("the sidebar collapses to icons without losing link names", () => {
  const s = stateAs("finance");
  const expanded = renderShell(s, { route: "register", navOpen: false }, "").value;
  assert.match(expanded, /<div class="layout">/);
  assert.match(expanded, /class="collapse-toggle"[^>]*aria-expanded="true"[^>]*aria-controls="main-nav"[^>]*title="Collapse sidebar"/);
  assert.doesNotMatch(expanded, /<a href="#\/register"[^>]*title=/);
  const collapsed = renderShell(s, { route: "register", navOpen: false, navCollapsed: true }, "").value;
  assert.match(collapsed, /<div class="layout nav-collapsed">/);
  assert.match(collapsed, /class="collapse-toggle"[^>]*aria-expanded="false"[^>]*title="Expand sidebar"/);
  for (const [route, label] of ROUTES) {
    // Each link keeps its text (visually hidden by CSS) and gains a tooltip
    assert.match(collapsed, new RegExp(`<a href="#/${route}"[^>]*title="${label}"[^>]*>[\\s\\S]*?<span class="nav-label">${label}</span></a>`));
  }
  const css = readFileSync(join(ROOT, "styles.css"), "utf-8");
  assert.match(css, /\.layout\.nav-collapsed \{ grid-template-columns: 72px 1fr; \}/);
  assert.match(css, /\.nav-collapsed \.side \.nav-label \{ position: absolute;[^}]*clip: rect\(0 0 0 0\)/);  // hidden visually, not from screen readers
  assert.match(css, /@media \(max-width: 900px\)[\s\S]*\.collapse-toggle \{ display: none; \}/);
});

test("the shell is honest and accessible", () => {
  const html = shell(stateAs("finance"));
  assert.match(html, /<a class="skip" href="#main">/);
  assert.match(html, /<main id="main" tabindex="-1">/);
  assert.match(html, /Demonstration only\./);
  assert.match(html, /Impersonate role \(demo\)/);
  assert.match(html, /aria-live="polite"/);
  assert.equal(count(html, "<select"), count(html, "<label>"));  // every select sits inside a label
});

test("tables, tabs, sort controls and buttons are accessible", () => {
  const s = stateAs("finance");
  const pages = [renderDashboard(s), renderRegister(s, DEFAULT_REGISTER), renderExceptions(s, "unknown"), renderMappings(s), renderReport(s)].map((h) => h.value);
  for (const html of pages) {
    assert.equal(count(html, "<table>"), count(html, "<caption>"));
    assert.equal(count(html, "<th "), count(html, 'scope="col"'));
    assert.doesNotMatch(html, /<button[^>]*>\s*<\/button>/); // no button without a name
  }
  const register = pages[1];
  assert.match(register, /aria-sort="ascending"[^>]*><button type="button" class="sort"/);
  const tabs = pages[2];
  assert.match(tabs, /role="tablist"/);
  assert.equal(count(tabs, 'aria-selected="true"'), 1);
  assert.match(tabs, /role="tabpanel"/);
  const review = renderReview(stateAs("cost_owner", SAM)).value;
  assert.match(review, /role="group" aria-label="Decide on /);
});

// --- security of the page itself ---

test("the prototype cannot reach any service", () => {
  const index = readFileSync(join(ROOT, "index.html"), "utf-8");
  assert.match(index, /Content-Security-Policy" content="default-src 'self'; script-src 'self';/);
  assert.doesNotMatch(index, /unsafe-inline|https?:\/\//);
  const files = ["styles.css", "index.html", ...readdirSync(join(ROOT, "src"), { recursive: true })
    .filter((f) => String(f).endsWith(".js")).map((f) => join("src", String(f)))];
  for (const file of files) {
    const text = readFileSync(join(ROOT, file), "utf-8");
    // Office XML namespace identifiers are workbook metadata, never network requests.
    const networkText = file.replaceAll('\\', '/') === 'src/xlsx.js'
      ? text.replace(/http:\/\/schemas\.openxmlformats\.org\/[a-zA-Z0-9/]+/g, '') : text;
    assert.doesNotMatch(networkText, /https?:\/\/(?!www\.w3)/i, file);
    assert.doesNotMatch(text, /service_role|postgres(ql)?:\/\/|supabase\.co|apikey|Bearer /i, file);
    assert.doesNotMatch(text, /XMLHttpRequest|WebSocket|sendBeacon|indexedDB/, file);
    // Only the theme bootstrap may persist its tested light/dark preference.
    if (file.replaceAll('\\', '/') !== 'src/theme.js') assert.doesNotMatch(text, /localStorage/, file);
  }
  const provider = readFileSync(join(ROOT, "src/data/provider.js"), "utf-8");
  assert.match(provider, /only reads a local file beside the page/);
});
