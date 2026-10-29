"""Command line: `python -m profit_centres validate|run`.

Reads local files only. Makes no calls to Xero, ConnectWise, Entra, Omega or Plane.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from profit_centres import approvals, ledger, owners, revenue
from profit_centres.audit import write_manifest
from profit_centres.sources import cost_review_v0


def _registers(registers: Path, known_line_ids: set[str] | None = None):
    owner_list, errors = owners.load_owners(registers / "owners.csv")
    rules, rule_errors = approvals.load_rules(registers / "approval_rules.csv")
    links, link_errors = revenue.load_links(registers / "revenue_links.csv", known_line_ids)
    return owner_list, rules, links, errors + rule_errors + link_errors


def _previous_period(period: str) -> str:
    year, month = map(int, period.split("-"))
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def cmd_validate(args) -> int:
    *_, errors = _registers(args.registers)
    for e in errors:
        print(e, file=sys.stderr)
    print(f"{len(errors)} register error(s)")
    return 1 if errors else 0


def cmd_run(args) -> int:
    try:
        date.fromisoformat(args.period + "-01")
    except ValueError:
        print(f"--period must be YYYY-MM, got {args.period!r}", file=sys.stderr)
        return 2

    loaded = cost_review_v0.load(args.v0)
    line_ids = {l.line_id for l in loaded.lines}
    owner_list, rules, links, errors = _registers(args.registers, line_ids)
    if errors:
        for e in errors:
            print(e, file=sys.stderr)
        print(f"Stopped: {len(errors)} register error(s). Fix the registers and re-run.", file=sys.stderr)
        return 1

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    owned, owner_exceptions = owners.apply_owners(loaded.lines, owner_list, args.period)
    revenue_exceptions = revenue.unlinked(loaded.lines, links, set(args.revenue_scope), args.period)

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
    owners.write_exception_queue(loaded.exceptions + owner_exceptions + revenue_exceptions, written["exception_queue"])
    revenue.write_link_status(links, written["revenue_links"])
    written["approval_pack"].write_text(
        approvals.build_pack(args.period, loaded.lines, owned, rules, _previous_period(args.period)), encoding="utf-8"
    )

    write_manifest(
        out / "run_manifest.json",
        inputs={
            "cost_review_v0": args.v0,
            "owners": args.registers / "owners.csv",
            "approval_rules": args.registers / "approval_rules.csv",
            "revenue_links": args.registers / "revenue_links.csv",
        },
        outputs=list(written.values()),
        parameters={
            "period": args.period,
            "baseline_start": args.baseline_start.isoformat() if args.baseline_start else "",
            "revenue_scope": ", ".join(sorted(args.revenue_scope)),
        },
    )
    exceptions = len(loaded.exceptions) + len(owner_exceptions) + len(revenue_exceptions)
    print(f"{len(loaded.lines)} lines, {len(owned)} owned, {exceptions} exception(s). Outputs in {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="profit_centres")
    parser.add_argument("--registers", type=Path, default=Path("registers"))
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("validate", help="check the registers; exit 1 on any error")

    run = sub.add_parser("run", help="build the ledger, exception queue and approval pack")
    run.add_argument("--v0", type=Path, required=True, help="GEIDIMCP-46 cost-review export (CSV)")
    run.add_argument("--period", required=True, help="approval month, YYYY-MM")
    run.add_argument("--out", type=Path, default=Path("outputs"))
    run.add_argument("--baseline-start", type=date.fromisoformat, help="flag entities with no lines back to this date")
    run.add_argument("--revenue-scope", action="append", default=[], metavar="SUPPLIER",
                     help="supplier whose lines need a hard revenue link (repeatable). Pilot not yet approved (plan 3.1)")

    args = parser.parse_args(argv)
    return cmd_validate(args) if args.command == "validate" else cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
