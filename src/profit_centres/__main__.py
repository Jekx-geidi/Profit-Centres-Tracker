"""Command line: `python -m profit_centres validate|run|review|load-db|review-db|verify-reference-pack`.

validate, run, review and verify-reference-pack read local files only and never open a
database connection. load-db is the one explicit, opt-in command that writes to a
PostgreSQL database, named only by the PROFIT_CENTRES_DATABASE_URL environment variable.
Nothing here calls Xero, ConnectWise, Entra, Omega, Plane, Fiscus/WTW, Wise or Supabase.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

from profit_centres import (
    approvals, card_spend, classify, decisions, ledger, mappings, owners, persistence, reporting, review, revenue,
)
from profit_centres.audit import verify_checksums, write_manifest
from profit_centres.pipeline import Pipeline, PipelineError, build, previous_period, validate_registers

REFERENCE_PACK_MANIFEST = Path("docs/Profit_Centres_AI_Reference_Pack/FILE_MANIFEST_SHA256.txt")
DATABASE_URL_ENV = "PROFIT_CENTRES_DATABASE_URL"
REPORTING_URL_ENV = "PROFIT_CENTRES_REPORTING_DATABASE_URL"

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


def cmd_load_db(args) -> int:
    try:
        p = _build(args)  # the same validation as run; nothing is written if it fails
    except PipelineError as err:
        return _report(err)
    payload = persistence.build_payload(p)
    if args.dry_run:
        print(json.dumps(payload.counts(), sort_keys=True))
        print("Dry run: nothing was written and no database was contacted.")
        return 0
    dsn = os.environ.get(DATABASE_URL_ENV)
    if not dsn:
        print(f"{DATABASE_URL_ENV} is not set. Set it in your own shell to a database you are authorised to load "
              "(docs/DATABASE.md section 9). Nothing was written.", file=sys.stderr)
        return 2
    try:
        import psycopg
    except ImportError:
        print('psycopg is not installed: pip install -e ".[db]". Nothing was written.', file=sys.stderr)
        return 2
    try:
        with psycopg.connect(dsn, autocommit=True, application_name="profit-centres-loader", connect_timeout=10) as conn:
            report = persistence.load(conn, payload, _parameters(args))
    except persistence.LoadError as err:
        code = f" (SQLSTATE {err.sqlstate})" if err.sqlstate else ""
        recorded = f" Failed run recorded as {err.failed_run}." if err.failed_run else ""
        print(f"Load failed{code}: {err}. Nothing from this import was kept.{recorded}", file=sys.stderr)
        return 1
    except psycopg.OperationalError:
        print(f"Could not connect to the database named by {DATABASE_URL_ENV} (details withheld). Nothing was written.",
              file=sys.stderr)
        return 2
    print(f"Loaded run {report.run_id}: {json.dumps(report.statuses, sort_keys=True)}")
    return 0


def cmd_review_db(args) -> int:
    from profit_centres._io import parse_period
    from profit_centres.audit import sha256_file

    try:
        parse_period(args.month)
    except ValueError as exc:
        print(f"--month: {exc}", file=sys.stderr)
        return 2
    dsn = os.environ.get(REPORTING_URL_ENV)
    if not dsn:
        print(f"{REPORTING_URL_ENV} is not set. Set it in your own shell to a read-only reporting login "
              "(docs/DATABASE.md section 10). Nothing was read.", file=sys.stderr)
        return 2
    try:
        import psycopg
    except ImportError:
        print('psycopg is not installed: pip install -e ".[db]"', file=sys.stderr)
        return 2
    try:
        with psycopg.connect(dsn, autocommit=False, application_name="profit-centres-review-db", connect_timeout=10) as conn:
            conn.read_only = True
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            try:
                report = reporting.fetch(conn, args.month)
            finally:
                conn.rollback()  # nothing to keep: the transaction was read-only
    except reporting.ReportError as err:
        print(f"Report refused: {err}. Nothing was read.", file=sys.stderr)
        return 1
    except psycopg.OperationalError:
        print(f"Could not connect to the database named by {REPORTING_URL_ENV} (details withheld).", file=sys.stderr)
        return 2
    except psycopg.Error as err:
        print(f"Report failed (SQLSTATE {err.sqlstate}): {err.diag.message_primary or type(err).__name__}", file=sys.stderr)
        return 1

    folder: Path = args.out / "db-reviews" / args.month
    folder.mkdir(parents=True, exist_ok=True)
    page = folder / "index.html"
    page.write_text(reporting.render(report), encoding="utf-8", newline="\n")
    manifest = {
        "month": args.month, "viewer": report.actor, "roles": report.roles, "schema_migrations": report.versions,
        "runs": [str(r[0]) for r in report.runs], "expense_lines": len(report.lines),
        "open_exceptions": sum(1 for x in report.exceptions if x["status"] == "open"), "page_sha256": sha256_file(page),
    }
    (folder / "report_manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Database review page for {args.month}: {page}")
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

def _server_service():
    """The shared read service, or (None, exit code) when it cannot start. Fails closed."""
    try:
        from profit_centres.server.config import ConfigError, ServerConfig
        from profit_centres.server.service import ReadService
        config = ServerConfig.from_env()
        return ReadService(verifier=config.verifier(), connect=config.connect()), 0
    except ImportError:
        print('The server needs the auth and db extras: pip install -e ".[auth,db]"', file=sys.stderr)
        return None, 2
    except ConfigError as err:
        print(f"Not started: {err}", file=sys.stderr)
        return None, 2


def cmd_serve_api(args) -> int:
    service, code = _server_service()
    if service is None:
        return code
    from profit_centres.server.http_api import make_http_server
    # Loopback only: there is no TLS here. A deployment puts an approved TLS proxy in front (docs/AUTH.md section 6).
    with make_http_server(service, args.port) as server:
        print(f"Read-only API on http://127.0.0.1:{args.port}/api/v1/ (Ctrl+C to stop)", file=sys.stderr)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def cmd_mcp(args) -> int:
    service, code = _server_service()
    if service is None:
        return code
    from profit_centres.server.config import mcp_token_source
    from profit_centres.server.mcp_stdio import McpServer
    McpServer(service, mcp_token_source()).serve()
    return 0


def cmd_mcp_demo(args) -> int:
    try:
        from profit_centres.server.demo import DEFAULT_DATA, DemoMcpServer, DemoService, NotSynthetic, load
    except ImportError:
        print('The MCP server needs the auth extra: pip install -e ".[auth]"', file=sys.stderr)
        return 2
    path = args.data or DEFAULT_DATA
    try:
        load(path)  # refuse to start on a missing or non-synthetic file
    except NotSynthetic as err:
        print(f"Not started: {err}", file=sys.stderr)
        return 2
    DemoMcpServer(DemoService(path)).serve()
    return 0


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
    load = sub.add_parser("load-db", help=f"opt-in: load one validated run into PostgreSQL named by ${DATABASE_URL_ENV}")
    _add_inputs(load)
    load.add_argument("--dry-run", action="store_true", help="validate and count what would be loaded; connect to nothing")
    review_db = sub.add_parser("review-db", help=f"opt-in: read-only review page from PostgreSQL named by ${REPORTING_URL_ENV}")
    review_db.add_argument("--month", required=True, help="month to report, YYYY-MM")
    review_db.add_argument("--out", type=Path, default=Path("outputs"))

    api = sub.add_parser("serve-api", help="opt-in: read-only HTTP API on 127.0.0.1 (docs/AUTH.md)")
    api.add_argument("--port", type=int, default=8780)
    sub.add_parser("mcp", help="opt-in: read-only MCP server over stdio (docs/AUTH.md)")
    demo = sub.add_parser("mcp-demo", help="read-only MCP over the prototype's synthetic dataset (no sign-in)")
    demo.add_argument("--data", type=Path, help="default: prototype/data/synthetic.json")

    verify = sub.add_parser("verify-reference-pack", help="check the reference pack against its SHA-256 manifest")
    verify.add_argument("--manifest", type=Path, default=REFERENCE_PACK_MANIFEST)

    args = parser.parse_args(argv)
    return {
        "validate": cmd_validate,
        "run": cmd_run,
        "review": cmd_review,
        "load-db": cmd_load_db,
        "review-db": cmd_review_db,
        "verify-reference-pack": cmd_verify_reference_pack,
        "serve-api": cmd_serve_api,
        "mcp": cmd_mcp,
        "mcp-demo": cmd_mcp_demo,
    }[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
