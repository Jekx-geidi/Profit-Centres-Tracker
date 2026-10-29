"""Build the prototype's synthetic dataset with the real Profit Centres engine.

    python prototype/tools/build_data.py            # writes prototype/data/source/* and prototype/data/synthetic.json

Every company, person, amount and reference here is invented. The source CSVs are written
first, then run through profit_centres.pipeline for each month, so ownership, rule coverage,
exceptions, card spend and mapping states come from the tested Python rules, not from the
browser. tests/test_prototype_data.py fails if the committed JSON drifts from this script.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from profit_centres import approvals  # noqa: E402
from profit_centres.model import make_line_id  # noqa: E402
from profit_centres.pipeline import build  # noqa: E402
from profit_centres.sources import fiscus  # noqa: E402

DATA = ROOT / "prototype" / "data"
SOURCE = DATA / "source"
PERIODS = ("2026-08", "2026-09", "2026-10")

NORTH, SOUTH, EAST = "Northwind Synthetic Pty Ltd", "Southwind Synthetic Inc", "Eastwind Synthetic LLC"
CARD_AUD, CARD_USD, CARD_PERSONAL = "Demo Card – AUD", "Demo Card – USD", "Demo Personal – AUD"

# (supplier, entity, currency, account, base amount, monthly step, recurring_class)
SUPPLIERS = [
    ("Cirrus Cloud Hosting", NORTH, "AUD", "6-410", "1180.00", "35.00", "recurring"),
    ("Lumen Licences", NORTH, "AUD", "6-420", "460.00", "20.00", "recurring"),
    ("Harbor Contractors", SOUTH, "PHP", "6-300", "42000.00", "0.00", "recurring"),
    ("Atlas Telecom", NORTH, "AUD", "6-430", "289.00", "6.00", "recurring"),
    ("Beacon Security", EAST, "USD", "6-440", "950.00", "0.00", "recurring"),
    ("Vertex Analytics", EAST, "USD", "6-450", "1400.00", "150.00", "recurring"),
    ("Nimbus Backup", NORTH, "AUD", "6-410", "210.00", "0.00", "recurring"),
    ("Keystone Legal", NORTH, "AUD", "6-600", "3300.00", "-900.00", "one-off"),
    ("Quill Office Supplies", NORTH, "AUD", "6-500", "84.00", "11.00", "one-off"),
    ("Orbit Travel", SOUTH, "PHP", "6-510", "15500.00", "2500.00", "one-off"),
]

OWNERS = [  # subject, entity, owner, centre_ref, evidence, confidence
    ("Cirrus Cloud Hosting", "", "alex.rivera@example.test", "CC-DEMO-IT", "synthetic: platform lead", "high"),
    ("Nimbus Backup", "", "alex.rivera@example.test", "CC-DEMO-IT", "synthetic: platform lead", "high"),
    ("Lumen Licences", NORTH, "sam.chen@example.test", "", "synthetic: licence register", "medium"),
    ("Atlas Telecom", "", "jordan.lee@example.test", "CC-DEMO-OPS", "synthetic: telecom contract", "high"),
    ("Harbor Contractors", "", "priya.nair@example.test", "CC-DEMO-OPS", "synthetic: delivery manager", "high"),
    ("Beacon Security", "", "morgan.diaz@example.test", "CC-DEMO-IT", "synthetic: security lead", "high"),
    ("Vertex Analytics", "", "morgan.diaz@example.test", "", "synthetic: analytics trial", "medium"),
    ("Keystone Legal", "", "sam.chen@example.test", "", "synthetic: proposed, unconfirmed", "low"),
]

RULES = [  # rule_id, owner, subject, max, currency, tolerance, from, to, revoked_at
    ("R-101", "alex.rivera@example.test", "Cirrus Cloud Hosting", "1200.00", "AUD", "5", "2026-07-01", "2026-12-31", ""),
    ("R-102", "sam.chen@example.test", "Lumen Licences", "500.00", "AUD", "0", "2026-07-01", "2026-12-31", "2026-10-01"),
    ("R-103", "jordan.lee@example.test", "Atlas Telecom", "300.00", "AUD", "0", "2026-07-01", "2026-09-30", ""),
    ("R-104", "alex.rivera@example.test", "Nimbus Backup", "210.00", "AUD", "0", "2026-07-01", "2026-12-31", ""),
]

MAPPINGS = [  # source_system, BU, centre, from, to, status, evidence, approved_by
    ("fiscus", "IT", "CC-DEMO-IT", "2026-07-01", "", "approved", "synthetic approval", "finance.demo@example.test"),
    ("fiscus", "Sales", "CC-DEMO-SALES-OLD", "2026-07-01", "2026-08-31", "approved", "synthetic approval", "finance.demo@example.test"),
    ("fiscus", "Sales", "CC-DEMO-SALES", "2026-09-01", "", "approved", "synthetic approval", "finance.demo@example.test"),
    ("fiscus", "Marketing", "CC-DEMO-MKT", "2026-07-01", "", "proposed", "synthetic proposal", ""),
    ("fiscus", "Operations", "CC-DEMO-OPS", "2026-07-01", "", "rejected", "synthetic: awaiting GEIDIMCP-48", ""),
]
FISCUS_UNITS = ("Administration", "Finance", "IT", "Marketing", "Operations", "Sales", "Unknown")

FISCUS_COLUMNS = fiscus.COLUMNS


def write_csv(path: Path, header, rows, bom=False, crlf=False) -> None:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n" if crlf else "\n")
    writer.writerow(header)
    writer.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((("﻿" if bom else "") + buf.getvalue()).encode("utf-8"))


def ledger_rows():
    rows = []
    for m, period in enumerate(PERIODS):
        for i, (supplier, entity, currency, account, base, step, kind) in enumerate(SUPPLIERS):
            if kind == "one-off" and (m + i) % 2:
                continue  # one-off suppliers appear in some months only
            amount = Decimal(base) + Decimal(step) * m
            day = 3 + (i * 2) % 24
            invoice = f"SYN-{period.replace('-', '')}-{i + 1:02d}"
            rows.append([entity, invoice, 1, f"{period}-{day:02d}", supplier, account, f"{supplier} {period}",
                         f"{amount:.2f}", currency, "", kind, ""])
            if supplier == "Harbor Contractors":  # withholding tax on the same bill
                rows.append([entity, invoice, 2, f"{period}-{day:02d}", supplier, "2-101", "Withholding tax",
                             f"{-amount * Decimal('0.02'):.2f}", currency, "", "", ""])
    # a credit note and a two-line bill
    rows.append([NORTH, "SYN-202610-CR", 1, "2026-10-21", "Cirrus Cloud Hosting", "6-410", "Credit for outage",
                 "-120.00", "AUD", "", "recurring", ""])
    rows.append([NORTH, "SYN-202610-LX", 1, "2026-10-12", "Lumen Licences", "6-420", "Seat add-on", "45.00", "AUD", "", "recurring", ""])
    rows.append([NORTH, "SYN-202610-LX", 2, "2026-10-12", "Lumen Licences", "6-420", "Seat add-on (second team)", "45.00", "AUD", "", "recurring", ""])
    return rows


def line_id(row) -> str:
    return make_line_id("xero", row[0], row[1], int(row[2]))


def decision_rows(ledger):
    """Owners' past decisions: most of August and September, a little of October."""
    owners = {o[0]: o[2] for o in OWNERS}
    out: dict[str, list] = {p: [] for p in PERIODS}
    hour = 0
    for row in ledger:
        if row[5] == "2-101" or row[4] not in owners or row[1].endswith("-LX") or row[1].endswith("-CR"):
            continue
        period = row[3][:7]
        if period == "2026-10" and row[4] not in ("Harbor Contractors", "Beacon Security"):
            continue
        hour += 1
        stamp = f"{_next_month(period)}-0{1 + hour % 8}T{8 + hour % 9:02d}:00:00+08:00"
        if row[4] == "Vertex Analytics" and period == "2026-09":
            out[period].append([period, line_id(row), owners[row[4]], "queried", "", stamp, "demo-review", "Usage jumped; asked vendor"])
            out[period].append([period, line_id(row), owners[row[4]], "approved", "", stamp.replace("T", "T1").replace("T1", "T", 1)[:11] + "18:30:00+08:00",
                                "demo-review", "Vendor confirmed new seats"])
        else:
            out[period].append([period, line_id(row), owners[row[4]], "approved", "", stamp, "demo-review", ""])
    for rows in out.values():
        rows.sort(key=lambda r: r[5])
    return out


def _next_month(period: str) -> str:
    y, m = map(int, period.split("-"))
    return f"{y + (m == 12)}-{1 if m == 12 else m + 1:02d}"


def fiscus_rows():
    by, at = "fiscus.owner.demo@example.test", "2026-10-25T00:00:00.000Z"

    def r(ts, typ, ref, parent, bal, amt, cur, payee, bu, status, desc=""):
        cb, ca = (by, at) if status != "uncategorised" else ("", "")
        return [ts, typ, ref, parent, bal, "out", amt, cur, payee, "Demo Cardholder", desc, bu, status, "", cb, ca]
    first = [
        r("2026-10-02T01:00:00.000Z", "payment", "W-5001", "", CARD_AUD, "129.00", "AUD", "Cirrus Cloud Hosting", "IT", "categorised"),
        r("2026-10-02T01:00:00.000Z", "fee", "FEE-W-5001", "W-5001", CARD_AUD, "2.58", "AUD", "Wise", "IT", "categorised"),
        r("2026-10-04T03:00:00.000Z", "payment", "W-5002", "", CARD_AUD, "64.90", "AUD", "Pixel Ads Network", "Marketing", "categorised"),
        r("2026-10-06T03:00:00.000Z", "payment", "W-5003", "", CARD_USD, "220.00", "USD", "Vertex Analytics", "Sales", "categorised"),
        r("2026-10-08T03:00:00.000Z", "payment", "W-5004", "", CARD_AUD, "48.50", "AUD", "Corner Cafe", "", "uncategorised"),
        r("2026-10-09T03:00:00.000Z", "payment", "W-5005", "", CARD_AUD, "310.00", "AUD", "Rideshare Demo", "Unknown", "unknown"),
        r("2026-10-11T03:00:00.000Z", "payment", "W-5006", "", CARD_AUD, "95.00", "AUD", "Atlas Telecom", "Operations", "categorised"),
        r("2026-10-14T03:00:00.000Z", "payment", "W-5007", "", CARD_PERSONAL, "40.00", "AUD", "Bookshop Demo", "IT", "categorised"),
        r("2026-09-30T14:30:00.000Z", "payment", "W-5008", "", CARD_AUD, "18.00", "AUD", "Parking Demo", "Sales", "categorised",
          "UTC 30 Sep is 1 Oct in Sydney"),
        r("2026-09-12T03:00:00.000Z", "payment", "W-4901", "", CARD_AUD, "75.00", "AUD", "Pixel Ads Network", "Marketing", "categorised"),
    ]
    later = [first[0], r("2026-10-08T03:00:00.000Z", "payment", "W-5004", "", CARD_AUD, "48.50", "AUD", "Corner Cafe", "Sales", "categorised")]
    return first, later


def bank_rows(ledger):
    header = ["source_system", "account_ref", "source_id", "source_version", "entity", "date", "direction", "amount", "currency",
              "transaction_type", "status", "counterparty", "description", "parent_source_id", "business_unit_ref",
              "matched_system", "matched_document_id", "match_method", "match_confidence", "evidence"]
    harbor = next(r for r in ledger if r[4] == "Harbor Contractors" and r[3].startswith("2026-10") and r[5] != "2-101")
    beacon = next(r for r in ledger if r[4] == "Beacon Security" and r[3].startswith("2026-10"))
    rows = [
        ["demo-bank", "DEMO-OPS-PHP", "B-9001", "1", SOUTH, "2026-10-16", "out", harbor[7], "PHP", "payment", "reconciled",
         "Harbor Contractors", "transfer out", "", "", "xero", harbor[1], "bank-rec", "high", "synthetic"],
        ["demo-bank", "DEMO-OPS-USD", "B-9002", "1", EAST, "2026-10-18", "out", beacon[7], "USD", "payment", "suggested",
         "Beacon Security", "card settlement", "", "", "xero", beacon[1], "amount-and-date", "medium", "synthetic"],
        ["demo-bank", "DEMO-OPS-AUD", "B-9003", "1", NORTH, "2026-10-19", "out", "37.40", "AUD", "payment", "reconciled",
         "Courier Demo", "courier", "", "", "", "", "", "", "synthetic"],
        ["demo-bank", "DEMO-OPS-AUD", "B-9004", "1", NORTH, "2026-10-20", "out", "5000.00", "AUD", "transfer", "reconciled",
         SOUTH, "intercompany float", "", "", "", "", "", "", "synthetic"],
        ["demo-bank", "DEMO-OPS-AUD", "B-9005", "1", NORTH, "2026-10-22", "in", "120.00", "AUD", "refund", "reconciled",
         "Cirrus Cloud Hosting", "outage credit", "", "", "", "", "", "", "synthetic"],
    ]
    return header, rows


def write_sources(SOURCE: Path = SOURCE):
    ledger = ledger_rows()
    write_csv(SOURCE / "cost_review_v0.csv", ["entity", "invoice_id", "line_number", "date", "supplier", "account_code",
              "description", "amount", "currency", "tracking", "recurring_class", "internal_or_passthrough"], ledger)
    regs = SOURCE / "registers"
    write_csv(regs / "owners.csv", ["subject", "entity", "owner_upn", "centre_ref", "evidence", "confidence", "effective_from",
              "effective_to", "assigned_by"], [[*o[:4], o[4], o[5], "2026-01-01", "", "finance.demo@example.test"] for o in OWNERS])
    write_csv(regs / "approval_rules.csv", ["rule_id", "owner_upn", "subject", "entity", "max_amount", "currency", "tolerance_pct",
              "valid_from", "valid_to", "created_by", "revoked_at"],
              [[r[0], r[1], r[2], "", r[3], r[4], r[5], r[6], r[7], r[1], r[8]] for r in RULES])
    write_csv(regs / "revenue_links.csv", ["cost_line_id", "revenue_source", "revenue_source_id", "customer_key", "method",
              "confidence", "evidence"], [])
    write_csv(regs / "business_unit_mappings.csv", ["source_system", "source_business_unit", "centre_ref", "effective_from",
              "effective_to", "status", "evidence", "approved_by"], MAPPINGS)
    write_csv(regs / "fiscus_balance_entities.csv", ["balance", "entity", "evidence", "approved_by"],
              [[CARD_AUD, NORTH, "synthetic", "finance.demo@example.test"], [CARD_USD, EAST, "synthetic", "finance.demo@example.test"]])
    (regs / "approvals").mkdir(parents=True, exist_ok=True)
    for old in (regs / "approvals").glob("*.csv"):
        old.unlink()
    for period, rows in decision_rows(ledger).items():
        if rows:
            write_csv(regs / "approvals" / f"{period}.csv", ["period", "line_id", "owner_upn", "decision", "rule_id", "decided_at",
                      "channel", "note"], rows)
    first, later = fiscus_rows()
    write_csv(SOURCE / "fiscus_export_1.csv", FISCUS_COLUMNS, first, bom=True, crlf=True)
    write_csv(SOURCE / "fiscus_export_2.csv", FISCUS_COLUMNS, later, bom=True, crlf=True)
    header, rows = bank_rows(ledger)
    write_csv(SOURCE / "bank_import.csv", header, rows)
    write_csv(SOURCE / "source_categories.csv", ["source_system", "business_unit"], [["fiscus", u] for u in FISCUS_UNITS])


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_dataset(SOURCE: Path = SOURCE) -> dict:
    write_sources(SOURCE)
    regs = SOURCE / "registers"
    inputs = dict(v0=SOURCE / "cost_review_v0.csv", registers=regs, reconciliation=[SOURCE / "bank_import.csv"],
                  fiscus_exports=[SOURCE / "fiscus_export_1.csv", SOURCE / "fiscus_export_2.csv"],
                  source_categories_path=SOURCE / "source_categories.csv", revenue_scope={"Lumen Licences"})
    runs = {p: build(period=p, **inputs) for p in PERIODS}
    last = runs[PERIODS[-1]]
    rules = {r.rule_id: r for r in last.rules}

    lines = []
    for l in sorted(last.lines, key=lambda l: (l.period, l.supplier, l.line_id)):
        owner = last.owned.get(l.line_id)
        evaluation = approvals.evaluate(l, owner.owner_upn, last.rules) if owner else None
        lines.append({
            "line_id": l.line_id, "source_system": l.source_system, "source_id": l.source_id, "line_index": l.line_index,
            "entity": l.entity, "supplier": l.supplier, "description": l.description, "account_code": l.account_code,
            "amount": str(l.amount), "currency": l.currency, "date": l.date.isoformat(), "period": l.period,
            "withholding_tax": str(l.withholding_tax), "recurring_class": l.recurring_class,
            "owner": owner.owner_upn if owner else None, "owner_confidence": owner.confidence if owner else None,
            "owner_evidence": owner.evidence if owner else None, "centre": (owner.centre_ref or None) if owner else None,
            "rule": evaluation.rule.rule_id if evaluation and evaluation.rule else None,
            "rule_note": evaluation.note if evaluation else "",
        })

    decisions = [{"period": d.period, "line_id": d.line_id, "owner": d.owner_upn, "decision": d.decision,
                  "rule_id": d.rule_id or None, "decided_at": d.decided_at.isoformat(), "channel": d.channel, "note": d.note}
                 for d in sorted(last.decisions, key=lambda d: (d.decided_at, d.line_id))]

    # The exception queue covers the whole ledger on every run, so it is taken once, from the latest run.
    exceptions = []
    for x in last.exceptions:
        key = hashlib.sha256(json.dumps([x.category.value, x.subject, x.reason, sorted(x.line_ids)]).encode()).hexdigest()[:12]
        exceptions.append({"id": f"X-{key}", "raised_at": x.raised_at, "category": x.category.value, "subject": x.subject,
                           "reason": x.reason, "information_needed": x.information_needed, "owner": x.owner or None,
                           "refs": sorted(x.line_ids), "status": "open"})
    exceptions.sort(key=lambda x: (x["category"], x["subject"], x["id"]))

    # Exact duplicates the engine collapsed: shown so Finance can see they were counted once.
    duplicates = [{"source": "fiscus", "kind": "identical row in two exports", "count": last.card.duplicates_ignored,
                   "detail": "Counted once; the second copy was ignored."},
                  {"source": "xero (cost review export)", "kind": "the same month imported again",
                   "count": sum(1 for l in last.lines if l.period == "2026-10"),
                   "detail": "RUN-005 re-imported October: every line was already stored, so nothing changed."}]

    card = []
    for t, state in last.card.rows():
        r = last.card.resolutions.get(t.raw_sha256)
        card.append({"key": ":".join(t.key), "wise_reference": t.wise_reference, "account": t.balance, "type": t.transaction_type,
                     "parent": t.parent_reference or None, "date": t.date.isoformat(), "period": t.period,
                     "timestamp_utc": t.timestamp_utc.isoformat(), "amount": str(t.amount), "currency": t.currency,
                     "payee": t.payee, "business_unit": t.business_unit_ref or None, "categorisation": t.state.value,
                     "mapping_status": r.status.value if r else None, "centre": (r.centre_ref or None) if r else None,
                     "entity": t.entity or None, "state": state})

    bank = []
    for c in last.classified:
        if c.version_state == "superseded":
            continue
        r = last.resolutions.get(c.tx.raw_sha256)
        bank.append({"key": ":".join(c.tx.key), "date": c.tx.date.isoformat(), "period": c.tx.date.strftime("%Y-%m"),
                     "counterparty": c.tx.counterparty_raw, "entity": c.tx.entity, "direction": c.tx.direction,
                     "amount": str(c.tx.amount), "currency": c.tx.currency, "class": c.cash_class.value if c.cash_class else None,
                     "reason": c.reason, "state": c.version_state,
                     "matched": [f"{d.system}:{d.document_id}" for d in c.tx.matched], "ledger_line_ids": list(c.ledger_line_ids),
                     "mapping_status": r.status.value if r else None})

    mappings = [{"source_system": m.source_system, "business_unit": m.source_business_unit, "centre": m.centre_ref,
                 "effective_from": m.effective_from.isoformat(), "effective_to": m.effective_to.isoformat() if m.effective_to else None,
                 "status": m.status, "evidence": m.evidence, "approved_by": m.approved_by or None} for m in last.mappings]

    # Import runs as load-db records them. The October file was imported twice (the second
    # run changes nothing: every line is stored once); one attempt failed and was rolled back.
    v0_sha = _sha(SOURCE / "cost_review_v0.csv")
    runs_out = []
    for i, (period, started, status, note) in enumerate([
            ("2026-08", "2026-09-02T01:10:00+00:00", "succeeded", ""), ("2026-09", "2026-10-02T01:05:00+00:00", "succeeded", ""),
            ("2026-10", "2026-11-02T01:00:00+00:00", "failed", "rolled back (SQLSTATE 23514)"),
            ("2026-10", "2026-11-02T01:20:00+00:00", "succeeded", ""), ("2026-10", "2026-11-03T01:00:00+00:00", "succeeded", "")]):
        ids = [l["line_id"] for l in lines if l["period"] == period] if status == "succeeded" else []
        runs_out.append({"id": f"RUN-{i + 1:03d}", "period": period, "kind": "import", "status": status, "operator": "pc_pipeline",
                         "started_at": started, "note": note, "inputs": [{"label": "cost_review_v0", "file": "cost_review_v0.csv",
                                                                           "sha256": v0_sha}], "line_ids": ids})

    return {
        "meta": {"synthetic": True, "generated_by": "prototype/tools/build_data.py", "periods": list(PERIODS),
                 "currencies_note": "Amounts are per currency; there is no approved conversion basis.",
                 "entities": [NORTH, SOUTH, EAST]},
        "people": {
            "finance.demo@example.test": "Finance (demo)", "reviewer.demo@example.test": "Reviewer (demo)",
            "payments.demo@example.test": "Payment approver (demo)", "admin.demo@example.test": "Administrator (demo)",
            "alex.rivera@example.test": "Alex Rivera (demo)", "sam.chen@example.test": "Sam Chen (demo)",
            "jordan.lee@example.test": "Jordan Lee (demo)", "priya.nair@example.test": "Priya Nair (demo)",
            "morgan.diaz@example.test": "Morgan Diaz (demo)"},
        "lines": lines, "decisions": decisions, "exceptions": exceptions, "card": card, "bank": bank,
        "rules": [{"id": r.rule_id, "owner": r.owner_upn, "subject": r.subject, "max_amount": str(r.max_amount),
                   "currency": r.currency, "tolerance_pct": str(r.tolerance_pct), "valid_from": r.valid_from.isoformat(),
                   "valid_to": r.valid_to.isoformat(), "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None}
                  for r in sorted(rules.values(), key=lambda r: r.rule_id)],
        "mappings": mappings, "fiscus_business_units": list(FISCUS_UNITS), "runs": runs_out, "duplicates": duplicates,
    }


def render(dataset: dict) -> str:
    return json.dumps(dataset, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    out = DATA / "synthetic.json"
    out.write_text(render(build_dataset()), encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
