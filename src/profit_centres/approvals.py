"""Standing approval rules and the monthly approval pack (plan 4.1, 4.2).

A rule covers a line only when all of these hold: same owner, matching
supplier (or "*"), matching entity and currency, the line date is inside the
validity window and before any revocation, the amount is positive, and the
amount is within max_amount + tolerance. Increases beyond tolerance, and
credits, always go to the owner.

Approval here means management accountability, not payment authority
(brief, "Separate accountability from approval authority"). Suzyn has not yet
confirmed this (QUESTIONS 21).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from profit_centres._io import parse_date, parse_decimal, parse_optional_date, read_rows
from profit_centres.model import ApprovalDecision, ApprovalRule, ExpenseLine, OwnerAssignment
from profit_centres.owners import UPN

COLUMNS = (
    "rule_id", "owner_upn", "subject", "entity", "max_amount", "currency", "tolerance_pct",
    "valid_from", "valid_to", "created_by", "revoked_at",
)


def load_rules(path: Path) -> tuple[list[ApprovalRule], list[str]]:
    rules: list[ApprovalRule] = []
    errors: list[str] = []
    seen: set[str] = set()
    for row_number, row in read_rows(path, COLUMNS):
        where = f"{path.name}:{row_number}"
        problems = [f"{where}: {c} is required" for c in COLUMNS if c not in ("entity", "revoked_at") and not row[c]]
        if row["rule_id"] in seen:
            problems.append(f"{where}: duplicate rule_id {row['rule_id']!r}")
        if row["owner_upn"] and not UPN.match(row["owner_upn"]):
            problems.append(f"{where}: owner_upn {row['owner_upn']!r} is not a UPN (name@domain)")
        if problems:
            errors.extend(problems)
            continue
        try:
            rule = ApprovalRule(
                rule_id=row["rule_id"], owner_upn=row["owner_upn"].lower(), subject=row["subject"],
                entity=row["entity"], max_amount=parse_decimal(row["max_amount"]), currency=row["currency"].upper(),
                tolerance_pct=parse_decimal(row["tolerance_pct"]), valid_from=parse_date(row["valid_from"]),
                valid_to=parse_date(row["valid_to"]), created_by=row["created_by"],
                revoked_at=parse_optional_date(row["revoked_at"]),
            )
        except ValueError as exc:
            errors.append(f"{where}: {exc}")
            continue
        if rule.max_amount <= 0:
            errors.append(f"{where}: max_amount must be positive")
        elif rule.tolerance_pct < 0:
            errors.append(f"{where}: tolerance_pct cannot be negative")
        elif rule.valid_to < rule.valid_from:
            errors.append(f"{where}: valid_to is before valid_from")
        else:
            seen.add(rule.rule_id)
            rules.append(rule)
    return rules, errors


@dataclass(frozen=True)
class Evaluation:
    line: ExpenseLine
    rule: ApprovalRule | None
    note: str  # why it was not auto-approved, when a rule nearly applied


def evaluate(line: ExpenseLine, owner_upn: str, rules: list[ApprovalRule]) -> Evaluation:
    applicable = [
        r for r in sorted(rules, key=lambda r: r.rule_id)
        if r.owner_upn == owner_upn
        and (r.subject == "*" or r.subject.casefold() == line.supplier.casefold())
        and (not r.entity or r.entity == line.entity)
        and r.currency == line.currency
    ]
    candidates = [
        r for r in applicable
        if r.valid_from <= line.date <= r.valid_to and (r.revoked_at is None or line.date < r.revoked_at)
    ]
    if not candidates:
        return Evaluation(line, None, _why_not(applicable, line))
    if line.amount <= 0:
        return Evaluation(line, None, "credit or zero amount: rules never auto-approve these")
    for rule in candidates:
        if line.amount <= rule.ceiling:
            return Evaluation(line, rule, "")
    best = candidates[0]
    return Evaluation(line, None, f"above {best.rule_id} ceiling {best.currency} {best.ceiling.quantize(Decimal('0.01'))}")


def _why_not(rules: list[ApprovalRule], line: ExpenseLine) -> str:
    """Name a rule that would have matched but for its dates, so the owner knows."""
    for r in rules:
        if r.revoked_at is not None and line.date >= r.revoked_at:
            return f"{r.rule_id} revoked {r.revoked_at}"
    for r in rules:
        return f"{r.rule_id} valid {r.valid_from} to {r.valid_to} only"
    return ""


def build_pack(
    period: str,
    lines: list[ExpenseLine],
    owned: dict[str, OwnerAssignment],
    rules: list[ApprovalRule],
    previous_period: str,
    decisions: dict[tuple[str, str], ApprovalDecision] | None = None,
) -> str:
    """One section per owner: one item per owner per month, not one per line."""
    current = [l for l in lines if l.period == period]
    previous = [l for l in lines if l.period == previous_period]

    by_owner: dict[str, list[Evaluation]] = defaultdict(list)
    unowned: list[ExpenseLine] = []
    for line in current:
        owner = owned.get(line.line_id)
        if owner is None:
            unowned.append(line)
        else:
            by_owner[owner.owner_upn].append(evaluate(line, owner.owner_upn, rules))

    out = [f"# Approval pack {period}", "",
           "Approval means \"I recognise this cost and it is still needed\". It is not payment approval.", ""]
    for upn in sorted(by_owner):
        evals = sorted(by_owner[upn], key=lambda e: (e.line.supplier, e.line.line_id))
        due = [e for e in evals if e.rule is None]
        auto = [e for e in evals if e.rule is not None]
        out += [f"## {upn}", "", f"{len(due)} to review, {len(auto)} covered by a standing rule.", ""]
        if due:
            out += ["### To review", "", "| Supplier | Entity | Date | Amount | Note | Decision | Line |", "|---|---|---|---|---|---|---|"]
            out += [
                f"| {e.line.supplier} | {e.line.entity} | {e.line.date} | {e.line.currency} {e.line.amount} | {e.note} "
                f"| {_decision_text((decisions or {}).get((period, e.line.line_id)))} | {e.line.line_id} |"
                for e in due
            ]
            out.append("")
        if auto:
            out += ["### Auto-approved by rule", "", "| Supplier | Entity | Date | Amount | Rule | Line |", "|---|---|---|---|---|---|"]
            out += [f"| {e.line.supplier} | {e.line.entity} | {e.line.date} | {e.line.currency} {e.line.amount} | {e.rule.rule_id} | {e.line.line_id} |" for e in auto]
            out.append("")
        changes = _changes(evals, previous, owned, upn)
        if changes:
            out += [f"### Changes vs {previous_period}", "", "| Supplier | Entity | Currency | Previous | This month |", "|---|---|---|---|---|"]
            out += [f"| {s} | {en} | {c} | {p} | {n} |" for (s, en, c), (p, n) in changes]
            out.append("")
    if unowned:
        totals: dict[str, Decimal] = defaultdict(Decimal)
        for l in unowned:
            totals[l.currency] += l.amount
        out += ["## Unowned", "",
                f"{len(unowned)} lines ({'; '.join(f'{c} {t}' for c, t in sorted(totals.items()))}) have no owner. See exception_queue.csv.", ""]
    if not current:
        out += [f"No expense lines dated in {period}.", ""]
    return "\n".join(out)


def _decision_text(d: ApprovalDecision | None) -> str:
    return f"{d.decision} {d.decided_at.date()} ({d.channel})" if d else ""


def _changes(evals, previous, owned, upn):
    now: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    for e in evals:
        now[(e.line.supplier, e.line.entity, e.line.currency)] += e.line.amount
    before: dict[tuple[str, str, str], Decimal] = defaultdict(Decimal)
    for l in previous:
        o = owned.get(l.line_id)
        if o is not None and o.owner_upn == upn:
            before[(l.supplier, l.entity, l.currency)] += l.amount
    keys = sorted(set(now) | set(before))
    return [(k, (before.get(k, Decimal("0.00")), now.get(k, Decimal("0.00")))) for k in keys if before.get(k) != now.get(k)]
