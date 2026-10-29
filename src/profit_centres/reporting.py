"""Read-only Finance review from the profit_centres database (`review-db`, docs/DATABASE.md §10).

The CSV `review` is unchanged. This reads what `load-db` and Finance stored, in one
read-only, repeatable-read transaction, as a login that can only read (profit_centres_reader)
and sees what RLS allows its user_roles entry to see.

What RLS hides is reported as "not visible to your role", never as zero or as "awaiting
decision". What the stored records cannot support (card spend amounts, Business Unit of a
card payment) is reported as not available, never estimated.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timezone
from decimal import Decimal

from profit_centres import db
from profit_centres.review import (
    CATEGORY_TITLES, CSS, NOT_AVAILABLE, currency_lines, e, money, per_currency, period_title, pill, table,
)

FULL_VIEW = {"finance", "reviewer", "admin"}  # roles that see every cost decision (0007)


class ReportError(Exception):
    """Refused before reading anything. Carries no connection details."""


def preflight(conn) -> tuple[str, list[str]]:
    """Return (actor, roles). Refuse privileged, writable, spoofed or mismatched connections."""
    role = conn.execute("select rolsuper, rolbypassrls from pg_roles where rolname = current_user").fetchone()
    if role is None or role[0] or role[1]:
        raise ReportError("refused: reporting must not run as a superuser or a role that bypasses row-level security")
    owner = conn.execute("select pg_get_userbyid(nspowner) = current_user from pg_namespace "
                         "where nspname = 'profit_centres'").fetchone()
    if owner is None:
        raise ReportError("refused: schema profit_centres not found")
    if owner[0]:
        raise ReportError("refused: reporting must not run as the schema owner (RLS does not apply to it)")
    if conn.execute("select coalesce(current_setting('request.jwt.claims', true), '')").fetchone()[0]:
        raise ReportError("refused: request.jwt.claims is set; the reader's identity must come from its login")
    writable = conn.execute(
        "select exists (select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'profit_centres' and c.relkind in ('r', 'v') "
        "and has_table_privilege(current_user, c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE'))").fetchone()[0]
    if writable:
        raise ReportError("refused: this login can write to profit_centres; use a login that is only in profit_centres_reader")
    # The role first: without one, RLS hides even the migration ledger.
    actor = conn.execute("select profit_centres.current_actor()").fetchone()[0]
    roles = [r[0] for r in conn.execute("select role from profit_centres.user_roles where actor = %s "
                                        "and revoked_at is null order by role", (actor,))]
    if not roles:
        raise ReportError("refused: this login has no active role in profit_centres.user_roles")
    found = [r[0] for r in conn.execute("select version from profit_centres.schema_migrations order by version")]
    expected = [p.name[:4] for p in db.migration_files()]
    if found != expected:
        raise ReportError(f"refused: database has migrations {found}, this code expects {expected}")
    return actor, roles


@dataclass
class Line:
    id: object
    line_id: str
    source_system: str
    source_id: str
    line_index: int
    entity_name: str
    entity_confirmed: bool
    supplier: str
    description: str
    amount: Decimal
    currency: str
    withholding_tax: Decimal
    line_date: date
    fingerprint: str
    loaded_by_run: object
    owner: str | None
    centre: str | None
    split: str | None
    decision: tuple | None = None  # (decision, decided_at, channel)
    decision_visible: bool = True
    covering_rule: str | None = None


@dataclass
class DbReport:
    month: str
    actor: str
    roles: list[str]
    versions: list[str]
    lines: list[Line]
    decisions: list[tuple]
    mappings: list[tuple]
    exceptions: list[dict]
    runs: list[tuple]
    inputs: dict = field(default_factory=dict)
    evidence: list[tuple] | None = None  # None: not visible to this role
    chain_problems: list[tuple] | None = None  # None: not verifiable by this role

    @property
    def full_view(self) -> bool:
        return bool(FULL_VIEW & set(self.roles))


def fetch(conn, month: str) -> DbReport:
    """All reads for one month. The caller runs this inside a read-only transaction."""
    actor, roles = preflight(conn)
    versions = [r[0] for r in conn.execute("select version from profit_centres.schema_migrations order by version")]
    year, mon = map(int, month.split("-"))
    first, last = date(year, mon, 1), date(year, mon, calendar.monthrange(year, mon)[1])

    rows = conn.execute("""
        select l.id, l.line_id, l.source_system, l.source_id, l.line_index, l.entity_name,
               coalesce(e.status = 'confirmed', false), l.supplier, l.description, l.amount, l.currency,
               l.withholding_tax, l.line_date, l.fingerprint, l.loaded_by_run, o.owner_upn, o.code,
               (select string_agg(c.code || ' ' || al.amount::text, ', ' order by c.code)
                  from profit_centres.allocation_lines al join profit_centres.cost_centres c on c.id = al.cost_centre_id
                 where al.allocation_id = (select a.id from profit_centres.cost_allocations a where a.expense_line_id = l.id
                                           order by a.created_at desc, a.id desc limit 1))
        from profit_centres.expense_lines l
        left join profit_centres.legal_entities e on e.id = l.legal_entity_id
        left join lateral (
          select a.owner_upn, c.code
          from profit_centres.ownership_assignments a
          left join profit_centres.cost_centres c on c.id = a.cost_centre_id and c.status = 'approved'
          where lower(a.subject_supplier) = lower(l.supplier)
            and (a.legal_entity_id is null or a.legal_entity_id = l.legal_entity_id)
            and l.line_date >= a.effective_from and (a.effective_to is null or l.line_date <= a.effective_to)
          order by (a.legal_entity_id is null), a.effective_from desc
          limit 1) o on true
        where l.period = %s
        order by l.supplier, l.line_date, l.line_id""", (month,)).fetchall()
    lines = [Line(*r) for r in rows]

    effective = {r[0]: r[1:] for r in conn.execute("""
        select distinct on (expense_line_id) expense_line_id, decision, decided_at, channel
        from profit_centres.cost_approval_decisions where period = %s
        order by expense_line_id, decided_at desc, chain_pos desc""", (month,))}
    full = bool(FULL_VIEW & set(roles))
    for line in lines:
        line.decision = effective.get(line.id)
        line.decision_visible = full or line.owner == actor
        if line.decision is None and line.owner and line.decision_visible:
            hit = conn.execute("select r.rule_code from profit_centres.cost_approval_rules r "
                               "where profit_centres.rule_covers(r.id, %s, %s) order by r.rule_code limit 1",
                               (line.id, line.owner)).fetchone()
            line.covering_rule = hit[0] if hit else None

    decisions = conn.execute("""
        select l.line_id, d.owner_upn, d.decision, coalesce(r.rule_code, ''), d.decided_at, d.channel, d.note, d.chain_pos,
               d.id = (select x.id from profit_centres.cost_approval_decisions x where x.expense_line_id = d.expense_line_id
                       and x.period = d.period order by x.decided_at desc, x.chain_pos desc limit 1)
        from profit_centres.cost_approval_decisions d
        join profit_centres.expense_lines l on l.id = d.expense_line_id
        left join profit_centres.cost_approval_rules r on r.id = d.rule_id
        where d.period = %s
        order by l.line_id, d.decided_at, d.chain_pos""", (month,)).fetchall()

    mappings = conn.execute("""
        select m.source_system, m.source_business_unit, coalesce(c.code, ''), m.status, m.effective_from, m.effective_to
        from profit_centres.business_unit_mappings m left join profit_centres.cost_centres c on c.id = m.cost_centre_id
        where m.effective_from <= %s and (m.effective_to is null or m.effective_to >= %s)
        order by m.source_system, lower(m.source_business_unit), m.status, m.effective_from""", (last, first)).fetchall()

    exceptions = [dict(zip(("category", "subject", "reason", "information_needed", "period", "status", "refs",
                            "line_id", "raised_at", "resolved_by", "resolved_at", "resolution"), r))
                  for r in conn.execute("""
        select x.category, x.subject, x.reason, x.information_needed, x.period, x.status, x.refs, l.line_id,
               x.raised_at, x.resolved_by, x.resolved_at, x.resolution
        from profit_centres.financial_exceptions x
        left join profit_centres.expense_lines l on l.id = x.expense_line_id
        where x.period = %s or l.period = %s or (x.period is null and x.expense_line_id is null and x.status = 'open')
        order by x.status, x.category, x.subject, x.reason, x.raised_at, x.id""", (month, month))]

    runs = conn.execute("""
        select r.id, r.run_kind, r.status, r.operator, r.tool_version, r.started_at, r.finished_at, r.outputs
        from profit_centres.processing_runs r
        where r.period = %s
           or exists (select 1 from profit_centres.expense_lines l where l.loaded_by_run = r.id and l.period = %s)
        order by r.started_at, r.id""", (month, month)).fetchall()
    inputs: dict = defaultdict(list)
    for run_id, label, name, digest in conn.execute(
            "select run_id, label, file_name, sha256 from profit_centres.run_inputs where run_id = any(%s) "
            "order by run_id, label", ([r[0] for r in runs],)):
        inputs[run_id].append((label, name, digest))

    evidence = None
    if "finance" in roles:  # RLS shows evidence references to Finance (and the pipeline) only
        evidence = conn.execute("""
            select source_system, evidence_kind, count(*), count(distinct (source_system, account_ref, source_key))
            from profit_centres.evidence_references where occurred_on between %s and %s
            group by source_system, evidence_kind order by source_system, evidence_kind""", (first, last)).fetchall()

    chain = conn.execute("select * from profit_centres.verify_cost_decision_chain()").fetchall() if full else None

    return DbReport(month, actor, roles, versions, lines, decisions, mappings, exceptions, runs, dict(inputs), evidence, chain)


# --- rendering (the CSV review page's design and helpers) ---

def _approval(line: Line) -> tuple[str, str]:
    if line.owner is None:
        return ("No owner", "bad")
    if not line.decision_visible:
        return ("Not visible to your role", "neutral")
    if line.decision is not None:
        kind = {"approved": "good", "auto-approved-by-rule": "good", "queried": "warn", "rejected": "bad"}[line.decision[0]]
        return (line.decision[0].replace("-", " ").capitalize(), kind)
    if line.covering_rule:
        return (f"Covered by rule {line.covering_rule}", "info")
    return ("Awaiting decision", "neutral")


def _utc(ts) -> str:
    """Timestamps in UTC whatever the server's or session's time zone, so pages are stable."""
    return ts.astimezone(timezone.utc).isoformat() if ts else "—"


def _short(value) -> str:
    return str(value)[:8]


def render(r: DbReport) -> str:
    totals = per_currency((l.currency, l.amount) for l in r.lines)
    owned = sum(1 for l in r.lines if l.owner)
    centred = sum(1 for l in r.lines if l.centre or l.split)
    status_counts: dict[str, int] = defaultdict(int)
    for l in r.lines:
        label, _ = _approval(l)
        status_counts["Covered by rule" if label.startswith("Covered by rule") else label] += 1
    open_x = [x for x in r.exceptions if x["status"] == "open"]
    closed_x = [x for x in r.exceptions if x["status"] != "open"]
    lines_by_exception: dict[str, list[str]] = defaultdict(list)
    for x in open_x:
        if x["line_id"]:
            lines_by_exception[x["line_id"]].append(x["reason"])

    warnings = _warnings(r)
    if r.evidence is None:
        evidence_html = (f'<p class="na">{NOT_AVAILABLE} to your role: evidence references are visible to Finance only '
                         "(they hold source account identifiers).</p>")
    elif not r.evidence:
        evidence_html = "<p>No bank or card evidence references dated in this month.</p>"
    else:
        evidence_html = "<ul class=\"plain\">" + "".join(
            f"<li>{e(s)} {e(k.replace('_', ' '))}: <strong>{n}</strong> ({keys} distinct)</li>" for s, k, n, keys in r.evidence) + "</ul>"
    evidence_html += ("<p class=\"note\">References only. The database stores no amount for bank or card lines, by design, "
                      "so card or bank spend totals are not available here and are never counted as expense.</p>")

    cards = [
        ("Period and entities", f"<p class=\"big\">{e(r.month)}</p><p>{e(', '.join(sorted({l.entity_name for l in r.lines}))) or NOT_AVAILABLE}</p>"),
        ("Accounting expense lines", currency_lines(totals)
         + f"<p class=\"note\">{len(r.lines)} stored lines, each counted once however often it was imported. "
           "Net of credits; withholding tax excluded; each currency on its own.</p>"),
        ("Ownership", f"<p class=\"big\">{owned} <span class=\"of\">of {len(r.lines)}</span></p><p>lines have an accountable owner.</p>"),
        ("Centre coverage", f"<p class=\"big\">{centred} <span class=\"of\">of {len(r.lines)}</span></p>"
                            "<p>lines have an approved centre (owner's default centre or an allocation).</p>"),
        ("Approval status", "<ul class=\"plain\">" + "".join(
            f"<li>{e(k)}: <strong>{v}</strong></li>" for k, v in sorted(status_counts.items())) + "</ul>"
            if status_counts else f"<p class=\"na\">{NOT_AVAILABLE}: no lines this month.</p>"),
        ("Open exceptions", f"<p class=\"big\">{len(open_x)}</p><p><a href=\"#exceptions\">See every exception</a></p>"),
        ("Bank and card evidence", evidence_html),
    ]
    out = [
        f'<section id="overview" aria-labelledby="h-overview"><h2 id="h-overview">Overview</h2>'
        f'<div class="cards">{"".join(f"<div class=card><h3>{e(t)}</h3>{b}</div>" for t, b in cards)}</div>'
        f'<div class="warnings" role="note"><h3>Data completeness</h3><ul>{"".join(f"<li>{e(w)}</li>" for w in warnings)}</ul></div></section>',
        _owners(r, lines_by_exception),
        _decisions(r),
        _mappings(r),
        _exceptions(open_x, closed_x),
        _runs(r),
    ]
    roles = ", ".join(r.roles)
    return (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n<meta name=\"robots\" content=\"noindex\">\n"
        f"<title>Expense review {e(r.month)} (database) · Profit Centres</title>\n<style>{CSS}</style>\n</head>\n<body>\n"
        "<a class=\"skip\" href=\"#main\">Skip to content</a>\n<header class=\"top\"><div class=\"wrap\">"
        "<p class=\"eyebrow\">Profit Centres · Monthly expense review · from the database</p>"
        f"<h1>{e(period_title(r.month))}</h1>"
        "<p class=\"ro\" role=\"note\"><strong>Read-only report.</strong> Read in one read-only transaction as "
        f"<strong>{e(r.actor)}</strong> ({e(roles)}); it shows what that role may see and records nothing. "
        "A cost-owner decision is management accountability, not payment approval.</p></div></header>\n"
        "<nav class=\"wrap toc\" aria-label=\"Sections\"><a href=\"#overview\">Overview</a><a href=\"#owners\">By owner</a>"
        "<a href=\"#approvals\">Approval records</a><a href=\"#mappings\">Business Units</a><a href=\"#exceptions\">Exceptions</a>"
        "<a href=\"#runs\">Runs</a></nav>\n<main id=\"main\" class=\"wrap\">\n" + "\n".join(out)
        + f"\n<footer class=\"inputs\"><p class=\"note\">Database schema migrations {e(', '.join(r.versions))}. "
          "Same database state and role give the same page.</p></footer>\n</main>\n</body>\n</html>\n"
    )


def _warnings(r: DbReport) -> list[str]:
    out = []
    succeeded = [run for run in r.runs if run[2] == "succeeded"]
    if not r.runs:
        out.append(f"No import run recorded for {r.month}: there may be no data for this month yet.")
    elif not succeeded:
        out.append(f"No successful import run for {r.month}; every attempt failed.")
    failed = [run for run in r.runs if run[2] == "failed"]
    if failed:
        out.append(f"{len(failed)} failed import attempt(s) this month; their data was rolled back (see Runs).")
    if len(succeeded) > 1:
        out.append(f"{len(succeeded)} successful imports touch this month. Lines are stored once each, so totals are not "
                   "multiplied; a changed source line is kept at its first version and raised as an exception.")
    unconfirmed = sorted({l.entity_name for l in r.lines if not l.entity_confirmed})
    if unconfirmed:
        out.append(f"Legal entity not confirmed by Finance for: {', '.join(unconfirmed)}.")
    hidden = sum(1 for l in r.lines if l.owner and not l.decision_visible)  # unowned lines have no decision to hide
    if hidden:
        out.append(f"Decisions on {hidden} line(s) owned by others are not visible to your role.")
    if r.chain_problems is None:
        out.append("Decision-history integrity is checked only for roles that see every decision.")
    elif r.chain_problems:
        out.append(f"Decision-history integrity check FAILED on {len(r.chain_problems)} record(s): see Approval records.")
    if not any(m[3] == "approved" for m in r.mappings):
        out.append("No approved Business Unit mapping is in force this month.")
    out.append("Business Unit coverage of card spend is not available from the database: evidence references keep no "
               "Business Unit, because WTW/Fiscus is its source. Use the CSV review with a Fiscus export for that.")
    return out


def _owners(r: DbReport, lines_by_exception) -> str:
    groups: dict[str, list[Line]] = defaultdict(list)
    for l in r.lines:
        groups[l.owner or ""].append(l)
    headers = ["Reference", "Supplier / description", "Entity", "Date", "Amount", "Centre", "Approval", "Source", "Open exceptions"]
    out = ['<section id="owners" aria-labelledby="h-owners"><h2 id="h-owners">Expenses by accountable owner</h2>']
    if not r.lines:
        out.append(f'<p class="empty">No accounting expense lines are stored for {e(r.month)}.</p>')
    for owner in sorted(groups, key=lambda o: (o == "", o)):
        rows = []
        for l in groups[owner]:
            label, kind = _approval(l)
            centre = e(l.centre) if l.centre else (f"Split: {e(l.split)}" if l.split else pill("Unallocated", "neutral"))
            rows.append([
                f"<code>{e(l.line_id)}</code>", f"{e(l.supplier)}<div class=\"sub\">{e(l.description)}</div>",
                e(l.entity_name), f'<span class="nw">{e(l.line_date)}</span>',
                f"<span class=\"cur\">{e(l.currency)}</span> {e(money(l.amount))}", centre, pill(label, kind),
                f"{e(l.source_system)}:{e(l.source_id)} line {e(l.line_index)}<div class=\"sub\">fingerprint "
                f"{e(l.fingerprint[:12])} · run {e(_short(l.loaded_by_run))}</div>",
                "<br>".join(e(x) for x in sorted(set(lines_by_exception.get(l.line_id, [])))) or "—",
            ])
        out.append(f"<h3>{e(owner) if owner else 'No accountable owner'}</h3>"
                   + table(f"Lines for {owner or 'no owner'}", headers, rows, numeric={4}))
    out.append("</section>")
    return "".join(out)


def _decisions(r: DbReport) -> str:
    rows = [[f"<code>{e(d[0])}</code>", e(d[1]), e(d[2]), e(d[3] or "—"), e(_utc(d[4])), e(d[5]), e(d[6] or "—"),
             pill("In effect", "good") if d[8] else pill("Superseded", "neutral"), e(d[7])] for d in r.decisions]
    if r.chain_problems is None:
        chain = f'<p class="na">Integrity check {NOT_AVAILABLE.lower()} to your role (it needs every decision).</p>'
    elif r.chain_problems:
        chain = "<p>" + pill("Integrity check failed", "bad") + "</p>" + table(
            "Records that no longer match the chain", ["Chain position", "Problem"],
            [[e(p[0]), e(p[1])] for p in r.chain_problems])
    else:
        chain = "<p>" + pill("Integrity check passed", "good") + " Every recorded decision matches its hash chain.</p>"
    scope = "" if r.full_view else '<p class="note">Your role sees only your own decisions.</p>'
    return ('<section id="approvals" aria-labelledby="h-approvals"><h2 id="h-approvals">Approval records</h2>' + scope + chain
            + table(f"Cost decisions recorded for {r.month}, with history",
                    ["Line", "Owner", "Decision", "Rule", "Decided at (UTC)", "Channel", "Note", "Status", "Chain"],
                    rows, numeric={8}, empty=f"No cost decisions visible for {r.month}.") + "</section>")


def _mappings(r: DbReport) -> str:
    kinds = {"approved": "good", "proposed": "warn", "rejected": "neutral"}
    rows = [[e(m[0]), e(m[1]), e(m[2] or "—"), pill(m[3], kinds[m[3]]), f"{e(m[4])} to {e(m[5] or 'open')}"] for m in r.mappings]
    return ('<section id="mappings" aria-labelledby="h-mappings"><h2 id="h-mappings">Business Unit mappings in force</h2>'
            + table(f"Mappings in force during {r.month}", ["Source", "Business Unit", "Centre", "Status", "Valid"], rows,
                    empty="No Business Unit mapping is in force this month.")
            + '<p class="note">Only approved mappings are ever applied. Coverage of card spend by Business Unit needs a '
              "Fiscus export (CSV review): the database keeps no Business Unit on evidence references.</p></section>")


def _exceptions(open_x: list[dict], closed_x: list[dict]) -> str:
    by_category: dict[str, list[dict]] = defaultdict(list)
    for x in open_x:
        by_category[x["category"]].append(x)
    out = [f'<section id="exceptions" aria-labelledby="h-exceptions"><h2 id="h-exceptions">Open exceptions ({len(open_x)})</h2>',
           '<p class="note">Account identifiers appear only as <code>account:</code>/<code>evidence:</code> pseudonyms.</p>']
    for category, title in CATEGORY_TITLES:
        items = by_category.get(category.value, [])
        rows = [[e(x["subject"]), e(x["reason"]), e(x["information_needed"]), e(x["period"] or "undated"),
                 "<br>".join(f"<code>{e(ref)}</code>" for ref in x["refs"]) or "—"] for x in items]
        out.append(f"<h3>{e(title)} <span class=\"count\">({len(rows)})</span></h3>")
        out.append(table(title, ["Subject", "Reason", "Information needed", "Period", "References"], rows, empty="None found."))
    rows = [[e(x["category"]), e(x["subject"]), e(x["status"]), e(x["resolution"] or "—"), e(x["resolved_by"] or "—"),
             e(_utc(x["resolved_at"]))] for x in closed_x]
    out.append(f"<h3>Resolved or dismissed <span class=\"count\">({len(rows)})</span></h3>")
    out.append(table("Closed exceptions", ["Category", "Subject", "Status", "Resolution", "By", "At (UTC)"], rows, empty="None."))
    out.append("</section>")
    return "".join(out)


def _runs(r: DbReport) -> str:
    kinds = {"succeeded": "good", "failed": "bad", "running": "warn"}
    rows = []
    for run in r.runs:
        run_id, kind, status, operator, version, started, finished, outputs = run
        files = "<br>".join(f"{e(label)}: {e(name)} <code>{e(digest[:16])}</code>" for label, name, digest in r.inputs.get(run_id, []))
        summary = "; ".join(f"{e(k)} {e(', '.join(f'{s} {n}' for s, n in sorted(v.items())))}"
                            for k, v in sorted((outputs or {}).items()) if isinstance(v, dict))
        if "error_sqlstate" in (outputs or {}):
            summary = f"rolled back (SQLSTATE {e(outputs['error_sqlstate'])})"
        rows.append([f"<code>{e(_short(run_id))}</code>", e(kind), pill(status, kinds.get(status, "neutral")), e(operator),
                     e(version), e(_utc(started)), e(_utc(finished)), summary or "—", files or "—"])
    return ('<section id="runs" aria-labelledby="h-runs"><h2 id="h-runs">Processing runs</h2>'
            + table(f"Runs that touched this month, oldest first", ["Run", "Kind", "Status", "Operator", "Tool", "Started (UTC)",
                                                                 "Finished (UTC)", "Result", "Inputs (SHA-256)"],
                    rows, empty="No processing run touched this month.") + "</section>")
