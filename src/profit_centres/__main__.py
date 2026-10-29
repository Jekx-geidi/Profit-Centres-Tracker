"""Command line: `python -m profit_centres validate|run`.

Reads local files only. Makes no calls to Xero, ConnectWise, Entra, Omega,
Plane, Fiscus or any reconciliation system.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from profit_centres import approvals, classify, decisions, ledger, owners, revenue
from profit_centres._io import parse_period
from profit_centres.audit import write_manifest
from profit_centres.sources import cost_review_v0
from profit_centres.sources.reconciliation import CsvReconciliationSource


def _registers(registers: Path, known_line_ids: set[str] | None = None):
    owner_list, errors = owners.load_owners(registers / "owners.csv")
    rules, rule_errors = approvals.load_rules(registers / "approval_rules.csv")
    links, link_errors = revenue.load_links(registers / "revenue_links.csv", known_line_ids)
    decision_list, decision_errors = decisions.load_decisions(registers / "approvals", {r.rule_id for r in rules})
    return owner_list, rules, links, decision_list, errors + rule_errors + link_errors + decision_errors


def _previous_period(period: str) -> str:
    year, month = map(int, period.split("-"))
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def _report(errors: list[str], what: str) -> None:
    for e in errors:
        print(e, file=sys.stderr)
    print(f"Stopped: {len(errors)} {what} error(s). Nothing was written.", file=sys.stderr)


def cmd_validate(args) -> int:
    *_, errors = _registers(args.registers)
    if args.previous_registers:
        errors += decisions.check_append_only(args.previous_registers / "approvals", args.registers / "approvals")
    for e in errors:
        print(e, file=sys.stderr)
    print(f"{len(errors)} register error(s)")
    return 1 if errors else 0


def cmd_run(args) -> int:
    try:
        parse_period(args.period)
    except ValueError as exc:
        print(f"--period: {exc}", file=sys.stderr)
        return 2

    loaded = cost_review_v0.load(args.v0)
    line_ids = {l.line_id for l in loaded.lines}
    owner_list, rules, links, decision_list, errors = _registers(args.registers, line_ids)
    if errors:
        _report(errors, "register")
        return 1

    bank = []
    for path in args.reconciliation:
        fetched = CsvReconciliationSource(path).fetch()
        errors += fetched.errors
        bank += fetched.transactions
    if errors:
        _report(errors, "reconciliation import")
        return 1

    owned, owner_exceptions = owners.apply_owners(loaded.lines, owner_list, args.period)
    decision_errors, decision_exceptions = decisions.check_against_ledger(decision_list, loaded.lines, owned, rules)
    if decision_errors:
        _report(decision_errors, "approval decision")
        return 1
    revenue_exceptions = revenue.unlinked(loaded.lines, links, set(args.revenue_scope), args.period)
    merged = classify.merge(bank)
    classified = classify.classify(merged, loaded.lines)
    bank_exceptions = classify.exceptions(classified, args.period)

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    written = {
        "expense_ledger": out / "expense_ledger.csv",
        "supplier_accounts": out / "supplier_accounts.csv",
        "coverage": out / "coverage.md",
        "exception_queue": out / "exception_queue.csv",
        "revenue_links": out / "revenue_link_status.csv",
        "approval_pack": out / f"approval_pack_{args.period}.md",
    }
    ledger.write_ledger(loaded.lines, written["expense_ledger"])
    ledger.write_supplier_accounts(loaded.lines, written["supplier_accounts"])
    written["coverage"].write_text(ledger.coverage_markdown(loaded.lines, args.v0.name, args.baseline_start), encoding="utf-8")
    all_exceptions = loaded.exceptions + owner_exceptions + decision_exceptions + revenue_exceptions + bank_exceptions
    owners.write_exception_queue(all_exceptions, written["exception_queue"])
    revenue.write_link_status(links, written["revenue_links"])
    written["approval_pack"].write_text(
        approvals.build_pack(args.period, loaded.lines, owned, rules, _previous_period(args.period), decisions.effective(decision_list)),
        encoding="utf-8",
    )
    if args.reconciliation:
        written["reconciliation_classification"] = out / "reconciliation_classification.csv"
        written["reconciliation_summary"] = out / "reconciliation_summary.md"
        classify.write_classification(classified, written["reconciliation_classification"])
        written["reconciliation_summary"].write_text(classify.summary_markdown(classified, merged), encoding="utf-8")

    inputs = {
        "cost_review_v0": args.v0,
        "owners": args.registers / "owners.csv",
        "approval_rules": args.registers / "approval_rules.csv",
        "revenue_links": args.registers / "revenue_links.csv",
    }
    inputs.update({f"approval_decisions_{p.stem}": p for p in sorted((args.registers / "approvals").glob("*.csv"))})
    inputs.update({f"reconciliation_{i + 1}": p for i, p in enumerate(args.reconciliation)})
    write_manifest(
        out / "run_manifest.json",
        inputs=inputs,
        outputs=list(written.values()),
        parameters={
            "period": args.period,
            "baseline_start": args.baseline_start.isoformat() if args.baseline_start else "",
            "revenue_scope": ", ".join(sorted(args.revenue_scope)),
        },
    )
    print(f"{len(loaded.lines)} lines, {len(owned)} owned, {len(classified)} bank rows, "
          f"{len(all_exceptions)} exception(s). Outputs in {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="profit_centres")
    parser.add_argument("--registers", type=Path, default=Path("registers"))
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="check the registers; exit 1 on any error")
    validate.add_argument("--previous-registers", type=Path, metavar="DIR",
                          help="an earlier copy of registers/; fails if any approval decision was changed or removed")

    run = sub.add_parser("run", help="build the ledger, exception queue and approval pack")
    run.add_argument("--v0", type=Path, required=True, help="GEIDIMCP-46 cost-review export (CSV)")
    run.add_argument("--period", required=True, help="approval month, YYYY-MM")
    run.add_argument("--out", type=Path, default=Path("outputs"))
    run.add_argument("--baseline-start", type=date.fromisoformat, help="flag entities with no lines back to this date")
    run.add_argument("--revenue-scope", action="append", default=[], metavar="SUPPLIER",
                     help="supplier whose lines need a hard revenue link (repeatable). Pilot not yet approved (plan 3.1)")
    run.add_argument("--reconciliation", action="append", default=[], type=Path, metavar="CSV",
                     help="local reconciliation export in the interchange format (repeatable; overlapping files are safe)")

    args = parser.parse_args(argv)
    return cmd_validate(args) if args.command == "validate" else cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
