"""Opt-in loader: one validated pipeline run → the profit_centres schema (docs/DATABASE.md §9).

Only `python -m profit_centres load-db` uses this; `run` and `review` never touch a
database. What is written, through the schema's own idempotent functions:

- expense lines (accounting documents, with their original coding and a fingerprint);
- evidence references for bank and Fiscus card lines: keys and fingerprints only, no
  amount, payee or cardholder (the source keeps its data);
- the run's exceptions, raised once while open;
- the run and the SHA-256 of every input file.

Never written: ownership, mappings, rules, entities (Finance's), approval decisions
(owners'), payment decisions. The loader connects as a pipeline login under RLS and
refuses privileged connections rather than working around a permission failure.

Everything is one transaction: a failure leaves no partial import. A bare 'failed' run
row is then recorded on its own, with the error class only.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from profit_centres import __version__, db
from profit_centres._io import PERIOD
from profit_centres.audit import sha256_file
from profit_centres.model import ExceptionCategory, ExpenseLine, FiscusTransaction
from profit_centres.pipeline import Pipeline

IMPORT_LOCK = "profit_centres.import"


class LoadError(Exception):
    """The import was refused or rolled back. Carries no connection details or source data."""

    def __init__(self, message: str, sqlstate: str = "", failed_run: str = ""):
        super().__init__(message)
        self.sqlstate = sqlstate
        self.failed_run = failed_run


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def pseudonym(source_system: str, account_ref: str, source_key: str) -> str:
    """Same formula as record_evidence in 0008: 16 hex chars of sha256('system:account:key')."""
    return hashlib.sha256(f"{source_system}:{account_ref}:{source_key}".encode("utf-8")).hexdigest()[:16]


def account_pseudonym(source_system: str, account_ref: str) -> str:
    return hashlib.sha256(f"{source_system}:{account_ref}".encode("utf-8")).hexdigest()[:16]


def line_fingerprint(line: ExpenseLine) -> str:
    """Every field of the line as loaded. Any change at the source changes it."""
    return _sha({
        "line_id": line.line_id, "source_system": line.source_system, "source_id": line.source_id,
        "line_index": line.line_index, "entity": line.entity, "supplier": line.supplier,
        "account_code": line.account_code, "description": line.description, "amount": str(line.amount),
        "currency": line.currency, "date": line.date.isoformat(), "tracking": line.tracking,
        "recurring_class": line.recurring_class, "internal_or_passthrough": line.internal_or_passthrough,
        "withholding_tax": str(line.withholding_tax),
    })


def fiscus_fingerprint(t: FiscusTransaction) -> str:
    """Content of a Fiscus row without the cardholder: the name is not kept, so it is not hashed either."""
    return _sha({
        "balance": t.balance, "wise_reference": t.wise_reference, "parent_reference": t.parent_reference,
        "type": t.transaction_type, "direction": t.direction, "timestamp_utc": t.timestamp_utc.isoformat(),
        "amount": str(t.amount), "currency": t.currency, "payee": t.payee, "description": t.description,
        "business_unit": t.business_unit_ref, "status": t.state.value, "note": t.note,
        "categorised_by": t.categorised_by, "categorised_at": t.categorised_at.isoformat() if t.categorised_at else "",
    })


@dataclass
class Payload:
    period: str
    expense_lines: list[dict]
    evidence: list[dict]
    exceptions: list[dict]
    inputs: list[tuple[str, str, str]]  # (label, file name, sha256)
    skipped_exceptions: int = 0  # evidence conflicts: the database raises its own

    def counts(self) -> dict[str, int]:
        return {"expense_lines": len(self.expense_lines), "evidence_references": len(self.evidence),
                "exceptions": len(self.exceptions), "inputs": len(self.inputs),
                "exceptions_left_to_the_database": self.skipped_exceptions}


def build_payload(p: Pipeline) -> Payload:
    lines = [{
        "line_id": l.line_id, "source_system": l.source_system, "source_id": l.source_id, "line_index": l.line_index,
        "entity_name": l.entity, "supplier": l.supplier, "account_code": l.account_code, "description": l.description,
        "amount": str(l.amount), "currency": l.currency, "withholding_tax": str(l.withholding_tax),
        "line_date": l.date.isoformat(), "tracking": l.tracking, "recurring_class": l.recurring_class,
        "internal_or_passthrough": l.internal_or_passthrough, "fingerprint": line_fingerprint(l),
    } for l in sorted(p.lines, key=lambda l: l.line_id)]

    evidence: dict[tuple, dict] = {}
    key_of: dict[str, tuple[str, str, str]] = {}  # "system:account:key" as exceptions spell it → parts
    for c in p.classified:  # every version of every reconciliation-import row
        t = c.tx
        key_of[":".join(t.key)] = t.key
        evidence[(*t.key, t.source_version, t.raw_sha256)] = {
            "source_system": t.source_system, "account_ref": t.account_ref, "source_key": t.source_id,
            "source_version": t.source_version, "evidence_kind": "bank_line", "occurred_on": t.date.isoformat(),
            "fingerprint": t.raw_sha256}
    if p.card is not None:
        for t, _state in p.card.rows():
            key_of[":".join(t.key)] = t.key
            fp = fiscus_fingerprint(t)
            evidence[(*t.key, "", fp)] = {
                "source_system": t.source_system, "account_ref": t.balance, "source_key": t.wise_reference,
                "source_version": "", "evidence_kind": "card_fee" if t.transaction_type == "fee" else "card_payment",
                "occurred_on": t.date.isoformat(), "fingerprint": fp}

    accounts = {(system, account) for system, account, _ in key_of.values()}
    ledger_ids = {l.line_id for l in p.lines}
    exceptions, skipped = [], 0
    for x in p.exceptions:
        evidence_refs = [r for r in x.line_ids if r in key_of]
        if x.category is ExceptionCategory.CONFLICTING_RECORDS and evidence_refs and len(evidence_refs) == len(x.line_ids):
            skipped += 1  # record_evidence raises the same conflict, authoritatively
            continue
        refs = [f"evidence:{pseudonym(*key_of[r])}" if r in key_of else r for r in x.line_ids]
        period = x.raised_at if PERIOD.match(x.raised_at) else None
        if period is None and x.raised_at:
            refs.append(f"source:{x.raised_at}")
        ledger_refs = [r for r in x.line_ids if r in ledger_ids]
        exceptions.append({
            "category": x.category.value,
            "subject": _hide_accounts(x.subject, accounts),
            "reason": _hide_accounts(x.reason, accounts),
            "information_needed": _hide_accounts(x.information_needed, accounts),
            "period": period,
            "refs": sorted(set(refs)),
            "expense_line": ledger_refs[0] if len(ledger_refs) == 1 else None,
            "evidence_key": list(key_of[evidence_refs[0]]) if len(evidence_refs) == 1 else None,
        })

    inputs = [(label, path.name, sha256_file(path)) for label, path in sorted(p.inputs.items()) if path.exists()]
    return Payload(p.period, lines, sorted(evidence.values(), key=lambda e: json.dumps(e, sort_keys=True)),
                   exceptions, inputs, skipped)


def _hide_accounts(text: str, accounts: set[tuple[str, str]]) -> str:
    """Account labels can name a person; exceptions are readable by every role."""
    for system, account in sorted(accounts, key=lambda a: -len(a[1])):
        if account and account in text:
            text = text.replace(account, f"account:{account_pseudonym(system, account)}")
    return text


@dataclass
class LoadReport:
    run_id: str
    statuses: dict[str, dict[str, int]] = field(default_factory=dict)


def preflight(conn) -> None:
    """Refuse anything but a pipeline login under RLS on the expected schema version."""
    role = conn.execute("select rolsuper, rolbypassrls from pg_roles where rolname = current_user").fetchone()
    if role is None or role[0] or role[1]:
        raise LoadError("refused: the loader must not run as a superuser or a role that bypasses row-level security")
    owner = conn.execute("select pg_get_userbyid(nspowner) = current_user from pg_namespace "
                         "where nspname = 'profit_centres'").fetchone()
    if owner is None:
        raise LoadError("refused: schema profit_centres not found; apply db/migrations first")
    if owner[0]:
        raise LoadError("refused: the loader must not run as the schema owner (RLS does not apply to it)")
    if conn.execute("select coalesce(current_setting('request.jwt.claims', true), '')").fetchone()[0]:
        raise LoadError("refused: request.jwt.claims is set; the loader's identity must come from its login")
    if not conn.execute("select profit_centres.has_role('pipeline')").fetchone()[0]:
        raise LoadError("refused: this login has no active 'pipeline' role in profit_centres.user_roles")
    found = [r[0] for r in conn.execute("select version from profit_centres.schema_migrations order by version")]
    expected = [p.name[:4] for p in db.migration_files()]
    if found != expected:
        raise LoadError(f"refused: database has migrations {found}, this code expects {expected}")


def load(conn, payload: Payload, parameters: dict[str, str]) -> LoadReport:
    """Write the payload in one transaction. The connection must be in autocommit mode."""
    import psycopg

    preflight(conn)
    statuses: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    try:
        with conn.transaction():
            conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (IMPORT_LOCK,))
            run_id = conn.execute(
                "insert into profit_centres.processing_runs (run_kind, period, tool_version, parameters) "
                "values ('import', %s, %s, %s) returning id",
                (payload.period, __version__, json.dumps(parameters, sort_keys=True))).fetchone()[0]
            for label, name, digest in payload.inputs:
                conn.execute("insert into profit_centres.run_inputs (run_id, label, file_name, sha256) values (%s, %s, %s, %s)",
                             (run_id, label, name, digest))

            entities = dict(conn.execute(
                "select name, id from profit_centres.legal_entities where status = 'confirmed'").fetchall())
            for line in payload.expense_lines:
                row = {**line, "legal_entity_id": str(entities[line["entity_name"]]) if line["entity_name"] in entities else None}
                status = conn.execute("select profit_centres.load_expense_line(%s, %s)", (run_id, json.dumps(row))).fetchone()[0]
                statuses["expense_lines"][status] += 1
            for ref in payload.evidence:
                status = conn.execute("select profit_centres.record_evidence(%s, %s)", (run_id, json.dumps(ref))).fetchone()[0]
                statuses["evidence_references"][status] += 1

            for item in payload.exceptions:
                row = {k: v for k, v in item.items() if k not in ("expense_line", "evidence_key")}
                if item["expense_line"]:
                    row["expense_line_id"] = str(conn.execute(
                        "select id from profit_centres.expense_lines where line_id = %s", (item["expense_line"],)).fetchone()[0])
                if item["evidence_key"]:
                    ids = conn.execute(
                        "select id from profit_centres.evidence_references where source_system = %s and account_ref = %s "
                        "and source_key = %s", item["evidence_key"]).fetchall()
                    if len(ids) == 1:
                        row["evidence_reference_id"] = str(ids[0][0])
                status = conn.execute("select profit_centres.raise_exception_once(%s, %s)", (run_id, json.dumps(row))).fetchone()[0]
                statuses["exceptions"][status] += 1

            outputs = {kind: dict(sorted(s.items())) for kind, s in sorted(statuses.items())}
            conn.execute("update profit_centres.processing_runs set status = 'succeeded', finished_at = now(), outputs = %s "
                         "where id = %s", (json.dumps(outputs), run_id))
    except psycopg.Error as exc:
        sqlstate = exc.sqlstate or ""
        message = exc.diag.message_primary or type(exc).__name__  # no DETAIL: it can quote row values
        raise LoadError(f"import rolled back: {message}", sqlstate, _record_failed_run(conn, payload, parameters, sqlstate)) from None
    return LoadReport(str(run_id), {k: dict(v) for k, v in outputs.items()})


def _record_failed_run(conn, payload: Payload, parameters: dict[str, str], sqlstate: str) -> str:
    """Best effort: a failed run with no data, so the attempt is visible."""
    import psycopg

    try:
        with conn.transaction():
            return str(conn.execute(
                "insert into profit_centres.processing_runs (run_kind, period, tool_version, parameters, status, finished_at, outputs) "
                "values ('import', %s, %s, %s, 'failed', now(), %s) returning id",
                (payload.period, __version__, json.dumps(parameters, sort_keys=True),
                 json.dumps({"error_sqlstate": sqlstate}))).fetchone()[0])
    except psycopg.Error:
        return ""
