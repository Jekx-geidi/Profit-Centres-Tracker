"""Command line: `python -m profit_centres validate|run|review|verify-reference-pack`.

Reads local files only. Makes no calls to Xero, ConnectWise, Entra, Omega,
Plane, Fiscus/WTW, Wise or Supabase.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from profit_centres import approvals, card_spend, classify, decisions, ledger, mappings, owners, review, revenue
from profit_centres.audit import verify_checksums, write_manifest
from profit_centres.pipeline import Pipeline, PipelineError, build, previous_period, validate_registers

REFERENCE_PACK_MANIFEST = Path("docs/Profit_Centres_AI_Reference_Pack/FILE_MANIFEST_SHA256.txt")

_previous_period = previous_period  # kept for callers of the earlier name


def _report(err: PipelineError) -> int:
    for e in err.errors:
        print(e, file=sys.stderr)
    print(f"Stopped: {len(err.errors)} {err.what} error(s). Nothing was written.", file=sys.stderr)
    return err.code


def _build(args) -> Pipeline:
    try:
        return build(
            v0=args.v0, registers=args.registers, period=args.period, reconciliation=args.reconciliation,
            baseline_start=args.baseline_start, revenue_scope=set(args.revenue_scope),
            source_categories_path=args.source_categories, fiscus_exports=args.fiscus,
        )
    except FileNotFoundError as exc:
        raise PipelineError("input file", [f"not found: {exc.filename}"], code=2) from exc


def _parameters(args) -> dict[str, str]:
    return {
        "period": args.period,
        "baseline_start": args.baseline_start.isoformat() if args.baseline_start else "",
        "revenue_scope": ", ".join(sorted(args.revenue_scope)),
    }


def cmd_validate(args) -> int:
    known = None
    errors: list[str] = []
    if args.source_categories:
        known, errors = mappings.load_source_categories(args.source_categories)
    *_, register_errors = validate_registers(args.registers, source_categories=known)
    errors += register_errors
    if args.previous_registers:
        errors += decisions.check_append_only(args.previous_registers / "approvals", args.registers / "approvals")
    for e in errors:
        print(e, file=sys.stderr)
    print(f"{len(errors)} register error(s)")
    return 1 if errors else 0


def cmd_run(args) -> int:
    try:
        p = _build(args)
    except PipelineError as err:
        return _report(err)

    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    written = {
        "expense_ledger": out / "expense_ledger.csv",
        "supplier_accounts": out / "supplier_accounts.csv",
        "coverage": out / "coverage.md",
        "exception_queue": out / "exception_queue.csv",
        "revenue_links": out / "revenue_link_status.csv",
        "approval_pack": out / f"approval_pack_{p.period}.md",
    }
    ledger.write_ledger(p.lines, written["expense_ledger"])
    ledger.write_supplier_accounts(p.lines, written["supplier_accounts"])
    written["coverage"].write_text(ledger.coverage_markdown(p.lines, args.v0.name, p.baseline_start), encoding="utf-8")
    owners.write_exception_queue(p.exceptions, written["exception_queue"])
    revenue.write_link_status(p.links, written["revenue_links"])
    written["approval_pack"].write_text(
        approvals.build_pack(p.period, p.lines, p.owned, p.rules, p.previous_period, p.effective_decisions),
        encoding="utf-8",
    )
    if p.bank_imported:
        written["reconciliation_classification"] = out / "reconciliation_classification.csv"
        written["reconciliation_summary"] = out / "reconciliation_summary.md"
        classify.write_classification(p.classified, written["reconciliation_classification"], p.resolutions)
        written["reconciliation_summary"].write_text(classify.summary_markdown(p.classified, p.merged), encoding="utf-8")
    if p.card is not None:
        written["fiscus_card_spend"] = out / "fiscus_card_spend.csv"
        card_spend.write_rows_csv(p.card, written["fiscus_card_spend"])

    write_manifest(out / "run_manifest.json", inputs=p.inputs, outputs=list(written.values()), parameters=_parameters(args))
    print(f"{len(p.lines)} lines, {len(p.owned)} owned, {len(p.classified)} bank rows, "
          f"{len(p.exceptions)} exception(s). Outputs in {out}")
    return 0


def cmd_review(args) -> int:
    try:
        p = _build(args)
    except PipelineError as err:
        return _report(err)

    folder: Path = args.out / "reviews" / p.period
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / "index.html"
    page.write_text(review.render(p), encoding="utf-8", newline="\n")
    write_manifest(folder / "review_manifest.json", inputs=p.inputs, outputs=[page], parameters=_parameters(args))
    print(f"Review page for {p.period}: {page}")
    return 0


def cmd_verify_reference_pack(args) -> int:
    if not args.manifest.is_file():
        print(f"{args.manifest}: not found", file=sys.stderr)
        return 2
    problems = verify_checksums(args.manifest)
    for problem in problems:
        print(problem, file=sys.stderr)
    print("reference pack OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


def _add_inputs(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--v0", type=Path, required=True, help="GEIDIMCP-46 cost-review export (CSV)")
    parser.add_argument("--period", required=True, help="approval month, YYYY-MM")
    parser.add_argument("--out", type=Path, default=Path("outputs"))
    parser.add_argument("--baseline-start", type=date.fromisoformat, help="flag entities with no lines back to this date")
    parser.add_argument("--revenue-scope", action="append", default=[], metavar="SUPPLIER",
                        help="supplier whose lines need a hard revenue link (repeatable). Pilot not yet approved (plan 3.1)")
    parser.add_argument("--reconciliation", action="append", default=[], type=Path, metavar="CSV",
                        help="local reconciliation export in the interchange format (repeatable; overlapping files are safe)")
    parser.add_argument("--source-categories", type=Path, metavar="CSV",
                        help="snapshot of each source's own Business Unit list, for checking mappings and bank lines")
    parser.add_argument("--fiscus", action="append", default=[], type=Path, metavar="CSV",
                        help="CSV downloaded from the Fiscus (WTW) export (repeatable). Card spend: never accounting expense")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="profit_centres")
    parser.add_argument("--registers", type=Path, default=Path("registers"))
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="check the registers; exit 1 on any error")
    validate.add_argument("--previous-registers", type=Path, metavar="DIR",
                          help="an earlier copy of registers/; fails if any approval decision was changed or removed")
    validate.add_argument("--source-categories", type=Path, metavar="CSV",
                          help="snapshot of each source's own Business Unit list; mappings must use names on it")

    _add_inputs(sub.add_parser("run", help="build the ledger, exception queue and approval pack"))
    _add_inputs(sub.add_parser("review", help="write the read-only monthly review page to <out>/reviews/<period>/index.html"))

    verify = sub.add_parser("verify-reference-pack", help="check the reference pack against its SHA-256 manifest")
    verify.add_argument("--manifest", type=Path, default=REFERENCE_PACK_MANIFEST)

    args = parser.parse_args(argv)
    return {
        "validate": cmd_validate,
        "run": cmd_run,
        "review": cmd_review,
        "verify-reference-pack": cmd_verify_reference_pack,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
