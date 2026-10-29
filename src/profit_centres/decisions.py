"""Approval-decision register: registers/approvals/<YYYY-MM>.csv (plan 4.4, MVP form).

Append-only. A changed mind is a new row with a later decided_at; the latest
row for a line in a period is the effective decision and every earlier row is
kept. Nothing here writes decisions: people add rows from whichever channel is
agreed (plan 4.3, not decided). Nothing creates auto-approved-by-rule rows
either; such a row is a person recording that a standing rule covered a line,
and it is checked against the rule.

Real decisions are gitignored (registers/approvals/*.csv). Production needs
access-controlled, tamper-evident storage: docs/RECONCILIATION_INTEGRATION.md §7.

A cost-owner decision is management accountability, not payment approval,
which stays with Finance (Suzyn).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from profit_centres._io import parse_period, read_rows
from profit_centres.approvals import evaluate
from profit_centres.model import (
    DECISIONS, ApprovalDecision, ApprovalRule, ExceptionCategory, ExceptionItem, ExpenseLine, OwnerAssignment,
)
from profit_centres.owners import UPN

COLUMNS = ("period", "line_id", "owner_upn", "decision", "rule_id", "decided_at", "channel", "note")
REQUIRED = ("period", "line_id", "owner_upn", "decision", "decided_at", "channel")
BY_RULE = "auto-approved-by-rule"


def load_decisions(directory: Path, rule_ids: set[str] | None = None) -> tuple[list[ApprovalDecision], list[str]]:
    """Every decision in every <YYYY-MM>.csv, and every validation error found."""
    decisions: list[ApprovalDecision] = []
    errors: list[str] = []
    if not directory.is_dir():
        return decisions, errors
    for path in sorted(directory.glob("*.csv")):
        try:
            file_period = parse_period(path.stem)
        except ValueError:
            errors.append(f"{path.name}: file name must be <YYYY-MM>.csv")
            continue
        file_decisions, file_errors = _load_file(path, file_period, rule_ids)
        decisions += file_decisions
        errors += file_errors
    return decisions, errors


def _load_file(path: Path, file_period: str, rule_ids: set[str] | None) -> tuple[list[ApprovalDecision], list[str]]:
    decisions: list[ApprovalDecision] = []
    errors: list[str] = []
    exact: dict[tuple[str, ...], int] = {}
    timed: dict[tuple[str, str, datetime], int] = {}
    last_at: datetime | None = None
    for row_number, row in read_rows(path, COLUMNS):
        where = f"{path.name}:{row_number}"
        problems = [f"{where}: {c} is required" for c in REQUIRED if not row[c]]
        if row["period"] and row["period"] != file_period:
            problems.append(f"{where}: period {row['period']} does not match the file ({file_period})")
        if row["decision"] and row["decision"] not in DECISIONS:
            problems.append(f"{where}: decision must be one of {', '.join(DECISIONS)}")
        if row["owner_upn"] and not UPN.match(row["owner_upn"]):
            problems.append(f"{where}: owner_upn {row['owner_upn']!r} is not a UPN (name@domain)")
        if row["decision"] == BY_RULE and not row["rule_id"]:
            problems.append(f"{where}: {BY_RULE} needs the rule_id")
        if row["decision"] != BY_RULE and row["rule_id"]:
            problems.append(f"{where}: rule_id is only for {BY_RULE}")
        if row["rule_id"] and rule_ids is not None and row["rule_id"] not in rule_ids:
            problems.append(f"{where}: rule_id {row['rule_id']} is not in approval_rules.csv")
        decided_at = None
        if row["decided_at"]:
            try:
                decided_at = datetime.fromisoformat(row["decided_at"])
                if decided_at.tzinfo is None:
                    problems.append(f"{where}: decided_at needs a UTC offset, e.g. 2026-11-03T09:15:00+08:00")
            except ValueError:
                problems.append(f"{where}: decided_at {row['decided_at']!r} is not an ISO 8601 date-time")

        signature = tuple(row[c] for c in COLUMNS)
        if signature in exact:
            problems.append(f"{where}: duplicate of row {exact[signature]}")
        exact.setdefault(signature, row_number)
        if decided_at is not None and decided_at.tzinfo is not None and not problems:
            same_time = (row["period"], row["line_id"], decided_at)
            if same_time in timed:
                problems.append(f"{where}: conflicts with row {timed[same_time]} (same line, same decided_at)")
            timed.setdefault(same_time, row_number)
            if last_at is not None and decided_at < last_at:
                problems.append(f"{where}: decided_at is earlier than the row above; append new decisions at the end")
            last_at = max(last_at, decided_at) if last_at else decided_at

        if problems:
            errors.extend(problems)
            continue
        decisions.append(ApprovalDecision(
            period=row["period"], line_id=row["line_id"], owner_upn=row["owner_upn"].lower(),
            decision=row["decision"], rule_id=row["rule_id"], decided_at=decided_at,
            channel=row["channel"], note=row["note"], source=where,
        ))
    return decisions, errors


def effective(decisions: list[ApprovalDecision]) -> dict[tuple[str, str], ApprovalDecision]:
    """(period, line_id) → the latest decision. Earlier ones stay in the register."""
    latest: dict[tuple[str, str], ApprovalDecision] = {}
    for d in sorted(decisions, key=lambda d: d.decided_at):
        latest[(d.period, d.line_id)] = d
    return latest


def check_append_only(before: Path, after: Path) -> list[str]:
    """Every row in the earlier register must still be there, unchanged and in order."""
    errors = []
    for old in sorted(before.glob("*.csv")):
        new = after / old.name
        if not new.exists():
            errors.append(f"{old.name}: removed (decision files are append-only)")
            continue
        old_lines = old.read_text(encoding="utf-8-sig").splitlines()
        new_lines = new.read_text(encoding="utf-8-sig").splitlines()
        if new_lines[: len(old_lines)] != old_lines:
            first = next((i for i, (a, b) in enumerate(zip(old_lines, new_lines)) if a != b), min(len(old_lines), len(new_lines)))
            errors.append(f"{old.name}:{first + 1}: existing row changed or removed (decision files are append-only)")
    return errors


def check_against_ledger(
    decisions: list[ApprovalDecision],
    lines: list[ExpenseLine],
    owned: dict[str, OwnerAssignment],
    rules: list[ApprovalRule],
) -> tuple[list[str], list[ExceptionItem]]:
    """Errors for decisions that contradict the ledger; exceptions for ones that need a person.

    Decisions are never dropped or rewritten here: a problem is reported and the row stays.
    """
    by_id = {l.line_id: l for l in lines}
    errors: list[str] = []
    issues: dict[tuple[str, str], list[ApprovalDecision]] = defaultdict(list)
    for d in decisions:
        line = by_id.get(d.line_id)
        if line is None:
            issues[("missing", d.period)].append(d)
        elif line.period != d.period:
            errors.append(f"{d.source}: line {d.line_id} is dated {line.date}, not in {d.period}")
        elif d.line_id not in owned or owned[d.line_id].owner_upn != d.owner_upn:
            issues[("not-owner", d.period)].append(d)
        elif d.decision == BY_RULE:
            covering = evaluate(line, d.owner_upn, rules).rule
            if covering is None or covering.rule_id != d.rule_id:
                issues[("rule-does-not-cover", d.period)].append(d)

    text = {
        "missing": ("decision refers to a line that is not in this ledger",
                    "whether the source export changed; the decision is kept either way"),
        "not-owner": ("decision recorded by someone who is not the line's accountable owner",
                      "confirmation from the accountable owner, or a fix to registers/owners.csv"),
        "rule-does-not-cover": ("decision cites a standing rule that does not cover this line "
                                "(revoked, expired, other owner, other supplier or above its ceiling)",
                                "a decision from the accountable owner; the cited rule cannot approve this line"),
    }
    category = {
        "missing": ExceptionCategory.EVIDENCE,
        "not-owner": ExceptionCategory.DECISIONS,
        "rule-does-not-cover": ExceptionCategory.RULES,
    }
    exceptions = [
        ExceptionItem(f"approval decisions {period}", *text[kind], period, "", tuple(sorted({d.line_id for d in ds})), category[kind])
        for (kind, period), ds in sorted(issues.items())
    ]
    return errors, exceptions
