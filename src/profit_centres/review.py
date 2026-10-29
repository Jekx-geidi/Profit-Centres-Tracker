"""Monthly expense review page: one static, read-only HTML file per period.

Rendered from a Pipeline run (the same computation as `run`). The page records
nothing and has no actions: decisions are made in the agreed channel and
appended to the decision register.

Rules the page keeps:
- every dynamic value is HTML-escaped;
- no external resources (no fonts, scripts, images or links off the page);
- no timestamps, so the same inputs give byte-identical pages;
- amounts are never summed across currencies;
- accounting expense and bank lines are never added together;
- missing data reads "Not available", never zero.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal
from html import escape
from typing import Iterable

from profit_centres import __version__
from profit_centres.approvals import evaluate
from profit_centres.audit import sha256_file
from profit_centres.classify import CashClass
from profit_centres.model import ExceptionCategory, ExpenseLine
from profit_centres.pipeline import Pipeline

NOT_AVAILABLE = "Not available"

CATEGORY_TITLES = (
    (ExceptionCategory.OWNERSHIP, "Unassigned or unconfirmed owners"),
    (ExceptionCategory.BUSINESS_UNIT_MAPPING, "Unmapped Business Units"),
    (ExceptionCategory.BANK_MATCHING, "Unmatched payments"),
    (ExceptionCategory.CONFLICTING_RECORDS, "Conflicting records"),
    (ExceptionCategory.RULES, "Expired, revoked or misapplied rules"),
    (ExceptionCategory.EVIDENCE, "Missing source evidence"),
    (ExceptionCategory.DECISIONS, "Approval decisions needing a person"),
    (ExceptionCategory.REVENUE_LINK, "Cost-to-revenue links"),
    (ExceptionCategory.LEGAL_ENTITY, "Legal entity not confirmed"),
    (ExceptionCategory.SOURCE_DATA, "Source data problems"),
)


def e(value: object) -> str:
    return escape("" if value is None else str(value), quote=True)


def money(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def per_currency(pairs: Iterable[tuple[str, Decimal]]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for currency, amount in pairs:
        totals[currency] += amount
    return dict(sorted(totals.items()))


def currency_lines(totals: dict[str, Decimal]) -> str:
    if not totals:
        return f'<span class="na">{NOT_AVAILABLE}</span>'
    return "".join(f'<div class="amt"><span class="cur">{e(c)}</span> {e(money(t))}</div>' for c, t in totals.items())


def pill(text: str, kind: str) -> str:
    return f'<span class="pill {e(kind)}">{e(text)}</span>'


def table(caption: str, headers: list[str], rows: list[list[str]], numeric: set[int] = frozenset(), empty: str = "None.") -> str:
    """Cells in `rows` are already-escaped HTML."""
    if not rows:
        return f'<p class="empty">{e(empty)}</p>'
    head = "".join(f'<th scope="col"{" class=num" if i in numeric else ""}>{e(h)}</th>' for i, h in enumerate(headers))
    body = "".join(
        "<tr>" + "".join(f'<td{" class=num" if i in numeric else ""}>{cell}</td>' for i, cell in enumerate(row)) + "</tr>"
        for row in rows
    )
    return (f'<div class="table-wrap" role="region" aria-label="{e(caption)}" tabindex="0"><table>'
            f'<caption>{e(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def period_title(period: str) -> str:
    year, month = map(int, period.split("-"))
    return f"{calendar.month_name[month]} {year}"


def render(p: Pipeline) -> str:
    lines = sorted((l for l in p.lines if l.period == p.period), key=lambda l: (l.supplier, l.date, l.line_id))
    exceptions_by_line: dict[str, list[str]] = defaultdict(list)
    for x in p.exceptions:
        for ref in x.line_ids:
            exceptions_by_line[ref].append(x.reason)

    status = {l.line_id: _approval(p, l) for l in lines}
    parts = [
        _overview(p, lines, status),
        _owner_tables(p, lines, status, exceptions_by_line),
        _approvals(p),
        _bank(p),
        _card(p),
        _exceptions(p, lines, status),
        _footer(p),
    ]
    title = f"Expense review {p.period}"
    return (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        "<meta name=\"robots\" content=\"noindex\">\n"
        f"<title>{e(title)} · Profit Centres</title>\n<style>{CSS}</style>\n</head>\n<body>\n"
        "<a class=\"skip\" href=\"#main\">Skip to content</a>\n"
        "<header class=\"top\"><div class=\"wrap\">"
        "<p class=\"eyebrow\">Profit Centres · Monthly expense review</p>"
        f"<h1>{e(period_title(p.period))}</h1>"
        "<p class=\"ro\" role=\"note\"><strong>Read-only report.</strong> It records nothing and approves nothing. "
        "Decisions are made in the agreed channel and added to the decision register. "
        "A cost-owner decision is management accountability, not payment approval.</p>"
        "</div></header>\n"
        "<nav class=\"wrap toc\" aria-label=\"Sections\"><a href=\"#overview\">Overview</a><a href=\"#owners\">By owner</a>"
        "<a href=\"#approvals\">Approval records</a><a href=\"#bank\">Bank lines</a><a href=\"#card\">Wise card spend</a>"
        "<a href=\"#exceptions\">Exceptions</a></nav>\n"
        "<main id=\"main\" class=\"wrap\">\n" + "\n".join(parts) + "\n</main>\n</body>\n</html>\n"
    )


def _approval(p: Pipeline, line: ExpenseLine) -> tuple[str, str, str]:
    """(label, pill kind, rule note) for one line."""
    owner = p.owned.get(line.line_id)
    if owner is None:
        return ("No owner", "bad", "")
    decision = p.effective_decisions.get((p.period, line.line_id))
    evaluation = evaluate(line, owner.owner_upn, p.rules)
    if decision is not None:
        kind = {"approved": "good", "auto-approved-by-rule": "good", "queried": "warn", "rejected": "bad"}[decision.decision]
        return (decision.decision.replace("-", " ").capitalize(), kind, evaluation.note)
    if evaluation.rule is not None:
        return (f"Covered by rule {evaluation.rule.rule_id}", "info", "")
    return ("Awaiting decision", "neutral", evaluation.note)


def _overview(p: Pipeline, lines: list[ExpenseLine], status) -> str:
    entities = sorted({l.entity for l in lines})
    owned = sum(1 for l in lines if l.line_id in p.owned)
    counts: dict[str, int] = defaultdict(int)
    for label, _, _ in status.values():
        counts["Covered by rule" if label.startswith("Covered by rule") else label] += 1
    approvals_html = "".join(f"<li>{e(k)}: <strong>{v}</strong></li>" for k, v in sorted(counts.items())) or f"<li>{NOT_AVAILABLE}</li>"

    if p.bank_imported:
        current = [c for c in p.classified if c.version_state == "current"]
        bank_rows = []
        for cls, label in ((CashClass.PAYMENT, "Payments matched to a document"),
                           (CashClass.POTENTIAL_EXPENSE, "Potential expenses (unconfirmed)"),
                           (CashClass.UNCERTAIN_MATCH, "Uncertain matches")):
            subset = [c for c in current if c.cash_class is cls and c.tx.date.strftime("%Y-%m") == p.period]
            bank_rows.append(f"<li>{e(label)}: <strong>{len(subset)}</strong>{currency_lines(per_currency((c.tx.currency, c.tx.amount) for c in subset)) if subset else ''}</li>")
        conflicts = len({t.key for t in p.merged.conflicts})
        bank_rows.append(f"<li>Unresolved conflicts: <strong>{conflicts}</strong> (amounts not totalled)</li>")
        bank_html = f"<ul class=\"plain\">{''.join(bank_rows)}</ul>"
    else:
        bank_html = f'<p class="na">{NOT_AVAILABLE}: no bank import was supplied for this run.</p>'

    warnings = _coverage_warnings(p)
    cards = [
        ("Period and entities", f"<p class=\"big\">{e(p.period)}</p><p>{e(', '.join(entities)) if entities else NOT_AVAILABLE}</p>"),
        ("Accounting expense lines",
         currency_lines(per_currency((l.currency, l.amount) for l in lines))
         + f"<p class=\"note\">{len(lines)} lines from accounting documents, net of credits. Withholding tax excluded. "
           "Each currency shown on its own: no conversion basis is approved.</p>"),
        ("Bank lines (evidence, not expense)", bank_html
         + "<p class=\"note\">Shown separately. Never added to accounting expense.</p>"),
        ("Wise card spend (WTW/Fiscus)", _card_overview(p)),
        ("Ownership", f"<p class=\"big\">{owned} <span class=\"of\">of {len(lines)}</span></p>"
                      f"<p>lines have an accountable owner. {len(lines) - owned} unassigned.</p>"),
        ("Approval status", f"<ul class=\"plain\">{approvals_html}</ul>"),
        ("Exceptions", f"<p class=\"big\">{len(p.exceptions)}</p><p><a href=\"#exceptions\">See every exception</a></p>"),
    ]
    cards_html = "".join(f'<div class="card"><h3>{e(t)}</h3>{body}</div>' for t, body in cards)
    warn_html = "".join(f"<li>{e(w)}</li>" for w in warnings)
    return (f'<section id="overview" aria-labelledby="h-overview"><h2 id="h-overview">Overview</h2>'
            f'<div class="cards">{cards_html}</div>'
            f'<div class="warnings" role="note"><h3>Source coverage</h3><ul>{warn_html}</ul></div></section>')


def _coverage_warnings(p: Pipeline) -> list[str]:
    out = []
    by_entity: dict[str, list[ExpenseLine]] = defaultdict(list)
    for l in p.lines:
        by_entity[l.entity].append(l)
    if p.baseline_start is None:
        out.append("No baseline start date was given, so coverage gaps were not checked.")
    else:
        for entity, group in sorted(by_entity.items()):
            first = min(l.date for l in group)
            if first > p.baseline_start:
                out.append(f"{entity}: no accounting lines from {p.baseline_start} to {first}. Treat as incomplete.")
    if not p.bank_imported:
        out.append("No bank import: bank payments, unmatched spend and Business Unit mapping are not shown.")
    if p.card is None:
        out.append("No Fiscus (WTW) export: Wise card spend is not shown.")
    if not any(m.status == "approved" for m in p.mappings):
        out.append("No approved Business Unit mappings: centres from Business Units are not available.")
    if not out:
        out.append("No coverage gaps found against the baseline.")
    return out


def _owner_tables(p: Pipeline, lines, status, exceptions_by_line) -> str:
    groups: dict[str, list[ExpenseLine]] = defaultdict(list)
    for l in lines:
        owner = p.owned.get(l.line_id)
        groups[owner.owner_upn if owner else ""].append(l)
    headers = ["Reference", "Supplier / description", "Entity", "Date", "Amount", "Centre",
               "Approval", "Rule note", "Evidence", "Exceptions"]
    out = ['<section id="owners" aria-labelledby="h-owners"><h2 id="h-owners">Expenses by accountable owner</h2>']
    if not lines:
        out.append(f'<p class="empty">No accounting expense lines dated in {e(p.period)}.</p>')
    for upn in sorted(groups, key=lambda u: (u == "", u)):
        rows = []
        for l in groups[upn]:
            owner = p.owned.get(l.line_id)
            label, kind, note = status[l.line_id]
            centre = owner.centre_ref if owner and owner.centre_ref else ""
            evidence = f"{l.source_system}:{l.source_id} line {l.line_index}"
            if owner:
                evidence += f" · owner: {owner.evidence} ({owner.confidence})"
            rows.append([
                f"<code>{e(l.line_id)}</code>",
                f"{e(l.supplier)}<div class=\"sub\">{e(l.description)}</div>",
                e(l.entity), f'<span class="nw">{e(l.date)}</span>',
                f"<span class=\"cur\">{e(l.currency)}</span> {e(money(l.amount))}",
                e(centre) if centre else pill("Unallocated", "neutral"),
                pill(label, kind),
                e(note) if note else "—",
                e(evidence),
                "<br>".join(e(r) for r in sorted(set(exceptions_by_line.get(l.line_id, [])))) or "—",
            ])
        heading = e(upn) if upn else "No accountable owner"
        out.append(f"<h3>{heading}</h3>" + table(f"Lines for {upn or 'no owner'}", headers, rows, numeric={4}))
    out.append('<p class="note">Business Unit is not available for accounting lines: the v0 export carries none. '
               "Centre comes from the owner register only when set; otherwise the line is unallocated.</p></section>")
    return "".join(out)


def _approvals(p: Pipeline) -> str:
    decisions = sorted((d for d in p.decisions if d.period == p.period), key=lambda d: (d.line_id, d.decided_at))
    effective = {id(d) for d in p.effective_decisions.values()}
    decision_rows = [[
        f"<code>{e(d.line_id)}</code>", e(d.owner_upn), e(d.decision), e(d.rule_id or "—"),
        e(d.decided_at.isoformat()), e(d.channel), e(d.note or "—"),
        pill("In effect", "good") if id(d) in effective else pill("Superseded", "neutral"), e(d.source),
    ] for d in decisions]

    year, month = map(int, p.period.split("-"))
    start, end = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    rule_rows = []
    for r in sorted(p.rules, key=lambda r: r.rule_id):
        if r.valid_to < start or r.valid_from > end:
            continue
        if r.revoked_at is not None and r.revoked_at <= start:
            state = pill(f"Revoked {r.revoked_at}", "bad")
        elif r.revoked_at is not None and r.revoked_at <= end:
            state = pill(f"Revoked {r.revoked_at} (mid-month)", "warn")
        else:
            state = pill("In force", "good")
        rule_rows.append([
            e(r.rule_id), e(r.owner_upn), e(r.subject), e(r.entity or "All"),
            f"<span class=\"cur\">{e(r.currency)}</span> {e(money(r.max_amount))} + {e(r.tolerance_pct)}%",
            f"{e(r.valid_from)} to {e(r.valid_to)}", state,
        ])
    return (
        '<section id="approvals" aria-labelledby="h-approvals"><h2 id="h-approvals">Approval records</h2>'
        + table(f"Decisions recorded for {p.period}, with history",
                ["Line", "Owner", "Decision", "Rule", "Decided at", "Channel", "Note", "Status", "Recorded in"],
                decision_rows, empty=f"No decisions recorded for {p.period}.")
        + table(f"Standing rules overlapping {p.period}",
                ["Rule", "Owner", "Supplier", "Entity", "Ceiling", "Valid", "State"], rule_rows,
                numeric={4}, empty=f"No standing rules overlap {p.period}.")
        + "</section>"
    )


def _bank(p: Pipeline) -> str:
    head = '<section id="bank" aria-labelledby="h-bank"><h2 id="h-bank">Bank lines</h2>'
    if not p.bank_imported:
        return head + f'<p class="na">{NOT_AVAILABLE}: no bank import was supplied for this run.</p></section>'
    kinds = {CashClass.PAYMENT: "good", CashClass.POTENTIAL_EXPENSE: "warn", CashClass.UNCERTAIN_MATCH: "warn",
             CashClass.EXCEPTION: "bad", CashClass.TRANSFER: "neutral", CashClass.CREDIT: "info",
             CashClass.EXCLUDED_BY_SOURCE: "neutral"}
    rows = []
    for c in p.classified:
        if c.version_state == "superseded":
            continue
        r = p.resolutions.get(c.tx.raw_sha256)
        if c.version_state == "conflict":
            cls = pill("Conflict: not totalled", "bad")
        else:
            cls = pill(c.cash_class.value.replace("_", " "), kinds[c.cash_class])
        rows.append([
            f"<code>{e(':'.join(c.tx.key))}</code><div class=\"sub\">v{e(c.tx.source_version)} · "
            f"{e(c.tx.source_file)}:{e(c.tx.source_row)}</div>",
            f'<span class="nw">{e(c.tx.date)}</span>',
            f"{e(c.tx.counterparty_raw or '—')}<div class=\"sub\">{e(c.tx.entity)}</div>",
            f"{e(c.tx.direction)} <span class=\"cur\">{e(c.tx.currency)}</span> {e(money(c.tx.amount))}",
            f"{cls}<div class=\"sub\">{e(c.reason)}</div>",
            e(" ".join(f"{d.system}:{d.document_id}" for d in c.tx.matched) or "—"),
            f"{e(c.tx.business_unit_ref or '—')}<div class=\"sub\">"
            + (e(r.centre_ref) if r and r.centre_ref else e(r.status.value.replace("_", " ")) if r else "not mapped")
            + "</div>",
        ])
    return head + table("Current and conflicting bank lines, every date in the import", [
        "Key and source", "Date", "Counterparty", "Amount", "Class and reason", "Matched document",
        "Business Unit and centre"], rows, numeric={3}, empty="The import contained no lines.") + (
        '<p class="note">Superseded versions are kept in reconciliation_classification.csv. '
        "Conflicting copies are listed but their amounts are in no total.</p></section>")


def _card_overview(p: Pipeline) -> str:
    if p.card is None:
        return f'<p class="na">{NOT_AVAILABLE}: no Fiscus export was supplied for this run.</p>'
    totals = p.card.totals(p.period)
    spend = {c: b["card_spend"] for c, b in totals.items() if b.get("card_spend")}
    conflicts = len({t.key for t in p.card.conflicts})
    return (currency_lines(spend)
            + f"<p class=\"note\">Payments plus their Wise fees, by Sydney date. Evidence of money out, not expense: "
              f"never added to accounting expense or bank lines. Unresolved conflicts: {conflicts} (not totalled).</p>")


def _card(p: Pipeline) -> str:
    head = '<section id="card" aria-labelledby="h-card"><h2 id="h-card">Wise card spend (WTW/Fiscus)</h2>'
    if p.card is None:
        return head + f'<p class="na">{NOT_AVAILABLE}: no Fiscus export was supplied for this run.</p></section>'
    totals = p.card.totals(p.period)
    total_rows = [[e(currency), *(e(money(b[k])) for k in ("payments", "fees", "card_spend", "credits"))]
                  for currency, b in totals.items()]
    state_kind = {"categorised": "good", "uncategorised": "warn", "unknown": "warn"}
    rows = []
    for t, state in p.card.rows():
        if t.period != p.period:
            continue
        r = p.card.resolutions.get(t.raw_sha256)
        rows.append([
            f"<code>{e(t.wise_reference)}</code><div class=\"sub\">{e(t.balance)} · {e(t.source_file)}:{e(t.source_row)}</div>",
            f"<span class=\"nw\">{e(t.date)}</span><div class=\"sub\">{e(t.timestamp_utc.isoformat())}</div>",
            f"{e(t.payee or '—')}<div class=\"sub\">{e(t.description)}</div>",
            e(t.transaction_type) + (f"<div class=\"sub\">of {e(t.parent_reference)}</div>" if t.parent_reference else ""),
            f"{e(t.direction)} <span class=\"cur\">{e(t.currency)}</span> {e(money(t.amount))}",
            (pill("Conflict: not totalled", "bad") if state == "conflict" else pill(t.state.value, state_kind[t.state.value]))
            + f"<div>{e(t.business_unit_ref or '—')}</div><div class=\"sub\">"
            + (e(r.centre_ref) if r and r.centre_ref else e(r.status.value.replace("_", " ")) if r else "not mapped")
            + "</div>",
            e(t.entity) if t.entity else pill("Not confirmed", "warn"),
        ])
    return (head
            + "<p class=\"note\">Rows from a Fiscus export, dated in Sydney time as Fiscus reports months. Fiscus is a "
              "transaction-data tool, not a reconciliation system: it does not say whether a payment is in Xero, so "
              "nothing here is counted as expense. The cardholder name is not shown.</p>"
            + table(f"Card spend by currency, {p.period}", ["Currency", "Payments", "Wise fees", "Card spend", "Credits"],
                    total_rows, numeric={1, 2, 3, 4}, empty=f"No card spend dated in {p.period}.")
            + table(f"Fiscus rows dated in {p.period}", [
                "Wise reference and source", "Date (Sydney) and UTC time", "Payee", "Type", "Amount",
                "Categorisation, Business Unit and centre", "Entity"], rows, numeric={4}, empty=f"No Fiscus rows dated in {p.period}.")
            + f"<p class=\"note\">Exact duplicate rows ignored: {p.card.duplicates_ignored}. Every kept row, any date, "
              "is in fiscus_card_spend.csv.</p></section>")


def _exceptions(p: Pipeline, lines, status) -> str:
    by_category: dict[ExceptionCategory, list] = defaultdict(list)
    for x in p.exceptions:
        by_category[x.category].append(x)
    out = [f'<section id="exceptions" aria-labelledby="h-exceptions"><h2 id="h-exceptions">Exceptions ({len(p.exceptions)})</h2>',
           '<p class="note">Every exception from this run is listed. Empty groups say so.</p>']
    for category, title in CATEGORY_TITLES:
        items = sorted(by_category.get(category, []), key=lambda x: (x.subject, x.reason))
        rows = [[e(x.subject), e(x.reason), e(x.information_needed), e(x.owner or "—"), str(len(x.line_ids)),
                 "<br>".join(f"<code>{e(ref)}</code>" for ref in x.line_ids) or "—"] for x in items]
        if category is ExceptionCategory.RULES:
            for l in lines:
                label, _, note = status[l.line_id]
                if note and ("revoked" in note or "valid" in note):
                    rows.append([e(f"{l.supplier} @ {l.entity}"), e(f"standing rule not applied: {note}"),
                                 e("a decision from the accountable owner"), e(p.owned[l.line_id].owner_upn),
                                 "1", f"<code>{e(l.line_id)}</code>"])
        out.append(f"<h3>{e(title)} <span class=\"count\">({len(rows)})</span></h3>")
        out.append(table(title, ["Subject", "Reason", "Information needed", "Owner", "Lines", "References"],
                         rows, numeric={4}, empty="None found."))
    out.append("</section>")
    return "".join(out)


def _footer(p: Pipeline) -> str:
    rows = [[e(label), e(path.name), f"<code>{e(sha256_file(path)[:16])}</code>"]
            for label, path in sorted(p.inputs.items()) if path.exists()]
    return ('<footer class="inputs"><h2>Inputs</h2>'
            + table("Files this page was generated from", ["Input", "File", "SHA-256 (first 16)"], rows)
            + f"<p class=\"note\">Generated by profit-centres {e(__version__)} from local files only. "
              "The same inputs give the same page.</p></footer>")


CSS = """
:root{--ink:#14202e;--muted:#4b5767;--line:#d8dee6;--bg:#f6f8fa;--card:#fff;--accent:#123c69;--accent-2:#0f6e6e;
--good-bg:#e3f4e8;--good:#14532d;--warn-bg:#fdf1d8;--warn:#7a4a03;--bad-bg:#fbe4e4;--bad:#8a1c1c;
--info-bg:#e2ecfb;--info:#163f8a;--neutral-bg:#eceff3;--neutral:#3a4452}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:0 16px}
.skip{position:absolute;left:-999px}.skip:focus{left:16px;top:8px;background:#fff;padding:6px 10px;z-index:9}
a{color:var(--accent)}a:focus-visible,[tabindex]:focus-visible{outline:3px solid var(--accent-2);outline-offset:2px}
.top{background:var(--accent);color:#fff;padding:28px 0 22px;border-bottom:4px solid var(--accent-2)}
.eyebrow{margin:0;font-size:13px;letter-spacing:.06em;text-transform:uppercase;opacity:.85}
h1{margin:4px 0 10px;font-size:30px;line-height:1.2}
.ro{margin:0;max-width:760px;background:rgba(255,255,255,.12);padding:10px 12px;border-radius:6px;font-size:14px}
.toc{display:flex;flex-wrap:wrap;gap:6px 18px;padding-top:14px;padding-bottom:4px;font-size:14px}
h2{font-size:21px;margin:34px 0 12px;padding-bottom:6px;border-bottom:1px solid var(--line)}
h3{font-size:16px;margin:22px 0 8px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px}
.card h3{margin:0 0 8px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.card p{margin:4px 0}.big{font-size:26px;font-weight:650}.of{font-size:15px;color:var(--muted);font-weight:400}
.amt{font-size:20px;font-weight:650;font-variant-numeric:tabular-nums}.cur{color:var(--muted);font-weight:600;font-size:.85em}
.note{color:var(--muted);font-size:13px}.na,.empty{color:var(--muted);font-style:italic}
.plain{list-style:none;margin:0;padding:0}.plain li{margin:3px 0}
.warnings{margin-top:14px;background:var(--warn-bg);border:1px solid #efd9a6;border-radius:8px;padding:10px 16px;color:var(--warn)}
.warnings h3{margin:4px 0}.warnings ul{margin:6px 0;padding-left:20px}
.table-wrap{overflow-x:auto;background:var(--card);border:1px solid var(--line);border-radius:8px;margin:8px 0 6px}
table{border-collapse:collapse;width:100%;font-size:14px}
caption{text-align:left;padding:8px 12px;color:var(--muted);font-size:13px}
th,td{padding:8px 12px;border-top:1px solid var(--line);text-align:left;vertical-align:top}
thead th{background:#eef2f6;font-size:12px;text-transform:uppercase;letter-spacing:.03em;color:var(--muted);white-space:nowrap}
td.num,th.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
tbody tr:nth-child(even){background:#fafbfc}
code{font:12px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;overflow-wrap:anywhere}
td code{white-space:nowrap}
.nw{white-space:nowrap}
.sub{color:var(--muted);font-size:12px}
.pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap;border:1px solid transparent}
.pill.good{background:var(--good-bg);color:var(--good);border-color:#b7dfc4}
.pill.warn{background:var(--warn-bg);color:var(--warn);border-color:#efd9a6}
.pill.bad{background:var(--bad-bg);color:var(--bad);border-color:#f0bcbc}
.pill.info{background:var(--info-bg);color:var(--info);border-color:#bcd0f2}
.pill.neutral{background:var(--neutral-bg);color:var(--neutral);border-color:#d3d9e1}
.count{color:var(--muted);font-weight:400}
.inputs{margin:40px 0 50px}
@media (max-width:600px){h1{font-size:24px}.big{font-size:22px}th,td{padding:7px 8px}
caption::after{content:" · scroll sideways for more columns"}}
@media print{.top{background:#fff;color:#000;border-bottom:2px solid #000}.ro{background:none;border:1px solid #000}
.toc,.skip{display:none}.table-wrap{overflow:visible;border:0}body{background:#fff}}
"""
