"""WTW/Fiscus export adapter and card-spend rules. Synthetic fixtures only; no live calls."""

from __future__ import annotations

import csv
import io
import socket
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from profit_centres import card_spend, mappings
from profit_centres.__main__ import main
from profit_centres.mappings import MappingStatus
from profit_centres.model import CategorisationState, ExceptionCategory
from profit_centres.pipeline import build
from profit_centres.sources import fiscus

FIXTURES = Path(__file__).parent / "fixtures"
REGISTERS = FIXTURES / "registers"
V0 = FIXTURES / "cost_review_v0_sample.csv"
SAMPLE = FIXTURES / "fiscus_export_sample.csv"
LATER = FIXTURES / "fiscus_export_later.csv"
AUD, USD, PERSONAL = "Synthetic Co – AUD", "Synthetic Co – USD", "Synthetic Personal – AUD"
CARDHOLDER = "Test Cardholder"

GOOD = {
    "date": "2026-10-02T01:00:00.000Z", "type": "payment", "wise_reference": "P-1", "parent_reference": "",
    "balance": AUD, "direction": "out", "net_amount": "10.00", "currency": "AUD", "payee": "Example",
    "made_by": CARDHOLDER, "description": "", "business_unit": "IT", "status": "categorised", "note": "",
    "categorised_by": "", "categorised_at": "",
}


def export(tmp_path: Path, rows: list[dict], name: str = "export.csv") -> Path:
    """Write rows the way the Fiscus export does: BOM, CRLF, RFC 4180."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fiscus.COLUMNS, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(rows)
    path = tmp_path / name
    path.write_bytes(("﻿" + buf.getvalue()).encode("utf-8"))
    return path


def loaded(*paths: Path):
    txs = []
    for p in paths:
        result = fiscus.load_export(p)
        assert result.errors == []
        txs += result.transactions
    return txs


def spend(*paths: Path, entities=None, unit_mappings=None):
    if entities is None:
        entities, _ = card_spend.load_balance_entities(REGISTERS / "fiscus_balance_entities.csv")
    if unit_mappings is None:
        unit_mappings, _ = mappings.load_mappings(REGISTERS / "business_unit_mappings.csv")
    return card_spend.build(loaded(*paths), entities, unit_mappings, None, "2026-10")


def by_ref(txs, ref, balance=AUD):
    return next(t for t in txs if t.wise_reference == ref and t.balance == balance)


# --- the adapter: verified format ---

def test_columns_are_the_verified_export_columns():
    assert fiscus.COLUMNS == (
        "date", "type", "wise_reference", "parent_reference", "balance", "direction", "net_amount", "currency",
        "payee", "made_by", "description", "business_unit", "status", "note", "categorised_by", "categorised_at")


def test_sample_export_parses_bom_crlf_and_decimal():
    txs = loaded(SAMPLE)
    assert len(txs) == 11
    p = by_ref(txs, "P-1001")
    assert p.amount == Decimal("120.00") and isinstance(p.amount, Decimal)
    assert p.balance == AUD  # en dash and BOM survive
    assert p.source_file == "fiscus_export_sample.csv" and p.source_row == 2 and len(p.raw_sha256) == 64


def test_spreadsheet_guard_is_removed():
    assert by_ref(loaded(SAMPLE), "P-1007").payee == "=SUM(A1)"
    assert fiscus.unguard("'-5") == "-5" and fiscus.unguard("'Hello") == "'Hello" and fiscus.unguard("O'Neil") == "O'Neil"


def test_cardholder_name_is_never_kept():
    txs = loaded(SAMPLE)
    assert all(t.made_by_present for t in txs)
    assert not any(CARDHOLDER in repr(t) for t in txs)


def test_states_are_preserved():
    txs = loaded(SAMPLE)
    assert by_ref(txs, "P-1002", USD).state is CategorisationState.UNKNOWN
    assert by_ref(txs, "P-1003").state is CategorisationState.UNCATEGORISED and by_ref(txs, "P-1003").business_unit_ref == ""


# --- time zone ---

@pytest.mark.parametrize("utc, sydney", [
    ("2026-09-30T14:30:00.000Z", date(2026, 10, 1)),   # AEST +10: next day, next month
    ("2026-10-03T13:59:00.000Z", date(2026, 10, 3)),   # 23:59 AEST, the night before DST starts
    ("2026-10-04T13:00:00.000Z", date(2026, 10, 5)),   # AEDT +11 after 4 Oct; +10 would give the 4th
    ("2026-10-31T13:30:00.000Z", date(2026, 11, 1)),   # AEDT: next month
    ("2026-04-04T13:30:00.000Z", date(2026, 4, 5)),    # still AEDT +11 on 4 Apr
    ("2026-04-05T13:30:00.000Z", date(2026, 4, 5)),    # AEST +10 after 5 Apr; +11 would give the 6th
    ("2026-10-02T09:00:00+08:00", date(2026, 10, 2)),  # any offset is accepted and converted
])
def test_utc_timestamps_become_sydney_dates_across_daylight_saving(tmp_path, utc, sydney):
    [t] = loaded(export(tmp_path, [{**GOOD, "date": utc}]))
    assert t.date == sydney


def test_sample_months_follow_sydney_time():
    txs = loaded(SAMPLE)
    assert by_ref(txs, "P-1004").period == "2026-10"  # UTC September
    assert by_ref(txs, "P-1005").period == "2026-11"  # UTC October


# --- invalid rows: rejected, never dropped ---

BAD = [
    ({"net_amount": "-5.00"}, "is not a non-negative amount"),
    ({"net_amount": "1e3"}, "is not a non-negative amount"),
    ({"net_amount": "12.5"}, "is not a non-negative amount"),
    ({"net_amount": "1,200.00"}, "is not a non-negative amount"),
    ({"net_amount": "abc"}, "is not a non-negative amount"),
    ({"currency": "aud"}, "is not a three-letter code"),
    ({"type": "refund"}, "type must be payment or fee"),
    ({"direction": "sideways"}, "direction must be in or out"),
    ({"date": ""}, "date is required"),
    ({"date": "2026-10-02T01:00:00"}, "has no UTC offset"),
    ({"date": "02/10/2026"}, "is not an ISO 8601 timestamp"),
    ({"wise_reference": ""}, "wise_reference is required"),
    ({"balance": ""}, "balance is required"),
    ({"type": "fee", "wise_reference": "FEE-P-1"}, "a fee needs its payment's parent_reference"),
    ({"type": "fee", "wise_reference": "X-1", "parent_reference": "P-1"}, "is not FEE-P-1"),
    ({"parent_reference": "P-0"}, "a payment cannot have a parent_reference"),
    ({"status": "parked"}, "status must be one of"),
    ({"status": "uncategorised"}, "uncategorised but has Business Unit"),
    ({"status": "unknown"}, "status unknown needs Business Unit"),
    ({"business_unit": ""}, "categorised needs a real Business Unit"),
    ({"business_unit": "Unknown"}, "categorised needs a real Business Unit"),
    ({"categorised_at": "yesterday"}, "categorised_at 'yesterday' is not an ISO 8601"),
]


@pytest.mark.parametrize("change, message", BAD)
def test_invalid_row_is_rejected_with_a_reason(tmp_path, change, message):
    result = fiscus.load_export(export(tmp_path, [{**GOOD, **change}]))
    assert result.transactions == []
    assert any(message in e for e in result.errors), result.errors


def test_no_row_is_silently_lost(tmp_path):
    rows = [{**GOOD, "wise_reference": f"P-{i}"} for i in range(5)] + [{**GOOD, **c} for c, _ in BAD]
    result = fiscus.load_export(export(tmp_path, rows))
    rejected = {e.split(":")[1] for e in result.errors}
    assert len(result.transactions) + len(rejected) == len(rows)


def test_missing_column_is_reported(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("date,type\n2026-10-02T01:00:00Z,payment\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing columns"):
        fiscus.load_export(path)


def test_live_read_stays_blocked():
    with pytest.raises(Exception, match="not agreed"):
        fiscus.load()


# --- identity, duplicates and conflicts ---

def test_wise_reference_is_not_assumed_unique_across_balances():
    s = spend(SAMPLE)
    keys = [t.key for t in s.current if t.wise_reference == "P-1001"]
    assert sorted(keys) == [("fiscus", AUD, "P-1001"), ("fiscus", USD, "P-1001")]


def test_same_export_twice_counts_once():
    once, twice = spend(SAMPLE), spend(SAMPLE, SAMPLE)
    assert twice.duplicates_ignored == 11
    assert [t.key for t in twice.current] == [t.key for t in once.current]
    assert twice.totals("2026-10") == once.totals("2026-10")


def test_changed_row_is_a_conflict_and_never_totalled():
    s = spend(SAMPLE, LATER)
    assert s.duplicates_ignored == 1  # P-1001 unchanged
    assert sorted(t.business_unit_ref for t in s.conflicts) == ["", "Finance"]  # both copies kept, neither chosen
    assert {t.wise_reference for t in s.conflicts} == {"P-1003"}
    assert s.totals("2026-10")["AUD"]["payments"] == Decimal("225.00")  # 255.00 without P-1003's 30.00
    [item] = [x for x in s.exceptions if x.category is ExceptionCategory.CONFLICTING_RECORDS]
    assert "fiscus_export_sample.csv:5" in item.information_needed and "fiscus_export_later.csv:3" in item.information_needed


# --- fees ---

def test_fee_parent_relationships(tmp_path):
    items = spend(SAMPLE).exceptions
    reasons = {x.reason: x.line_ids for x in items}
    assert reasons["fee whose payment is not in the export"] == (f"fiscus:{AUD}:FEE-P-9999",)
    fee_issues = [x for x in items if x.reason.startswith("fee")]
    assert not any(ref.endswith(":FEE-P-1001") for x in fee_issues for ref in x.line_ids)  # its payment is present

    mismatch = export(tmp_path, [GOOD, {**GOOD, "type": "fee", "wise_reference": "FEE-P-1", "parent_reference": "P-1",
                                         "net_amount": "0.50", "business_unit": "Finance"}])
    assert any("differs from its payment's" in x.reason for x in spend(mismatch).exceptions)


def test_fee_on_a_conflicting_payment_is_flagged(tmp_path):
    changed = export(tmp_path, [{**GOOD, "wise_reference": "P-1001", "net_amount": "121.00", "date": "2026-10-02T01:00:00.000Z",
                                 "payee": "Example SaaS", "description": "Card payment",
                                 "categorised_by": "owner@example.test", "categorised_at": "2026-10-10T00:00:00.000Z"}])
    reasons = {x.reason for x in spend(SAMPLE, changed).exceptions}
    assert "fee whose payment is in conflict" in reasons


# --- Business Units and entities ---

def test_business_unit_states_stay_distinct():
    s = spend(SAMPLE)
    status = lambda ref, bal=AUD: s.resolutions[by_ref(s.current, ref, bal).raw_sha256]
    assert (status("P-1001").status, status("P-1001").centre_ref) == (MappingStatus.MAPPED, "CC-TEST-IT")
    assert status("P-1002", USD).status is MappingStatus.UNKNOWN_AT_SOURCE
    assert status("P-1003").status is MappingStatus.UNCATEGORISED
    assert status("P-1004").status is MappingStatus.PROPOSAL_ONLY
    assert by_ref(s.current, "P-1008").raw_sha256 not in s.resolutions  # money in is not mapped
    categories = {x.reason: x.category for x in s.exceptions}
    assert categories["parked as \"Unknown\" at the source"] is ExceptionCategory.BUSINESS_UNIT_MAPPING
    assert categories["no Business Unit at the source (uncategorised)"] is ExceptionCategory.BUSINESS_UNIT_MAPPING


def test_entity_comes_only_from_the_register():
    s = spend(SAMPLE)
    assert by_ref(s.current, "P-1001").entity == "Geidi IT Services"
    assert by_ref(s.current, "P-1006", PERSONAL).entity == ""
    [item] = [x for x in s.exceptions if x.category is ExceptionCategory.LEGAL_ENTITY]
    assert item.subject == f"Fiscus balance {PERSONAL}"

    none = spend(SAMPLE, entities={})
    assert {x.subject for x in none.exceptions if x.category is ExceptionCategory.LEGAL_ENTITY} == {
        f"Fiscus balance {b}" for b in (AUD, USD, PERSONAL)}


def test_entity_register_validation(tmp_path):
    path = tmp_path / "e.csv"
    path.write_text("balance,entity,evidence,approved_by\nA,E,ev,x@x.test\nA,F,ev,x@x.test\nB,,ev,x@x.test\n", encoding="utf-8")
    entities, errors = card_spend.load_balance_entities(path)
    assert entities == {"A": "E"}
    assert any("listed twice" in e for e in errors) and any("entity required" in e for e in errors)


def test_production_entity_register_is_header_only():
    path = Path(__file__).parents[1] / "registers" / "fiscus_balance_entities.csv"
    assert card_spend.load_balance_entities(path) == ({}, [])


# --- totals ---

def test_currencies_are_never_combined_and_credits_are_separate():
    totals = spend(SAMPLE).totals("2026-10")
    assert totals == {
        "AUD": {"payments": Decimal("255.00"), "fees": Decimal("3.40"), "card_spend": Decimal("258.40"), "credits": Decimal("5.00")},
        "USD": {"payments": Decimal("149.00"), "fees": Decimal("0"), "card_spend": Decimal("149.00"), "credits": Decimal("0")},
    }


def test_november_row_is_not_in_october():
    assert spend(SAMPLE).totals("2026-11")["AUD"]["payments"] == Decimal("60.00")


# --- pipeline, outputs and review page ---

def run(out: Path, *extra: str, command: str = "run") -> int:
    return main(["--registers", str(REGISTERS), command, "--v0", str(V0), "--period", "2026-10", "--out", str(out), *extra])


def test_card_spend_never_enters_the_ledger(tmp_path):
    assert run(tmp_path / "a") == 0
    assert run(tmp_path / "b", "--fiscus", str(SAMPLE)) == 0
    assert (tmp_path / "a/expense_ledger.csv").read_bytes() == (tmp_path / "b/expense_ledger.csv").read_bytes()
    assert (tmp_path / "a/coverage.md").read_bytes() == (tmp_path / "b/coverage.md").read_bytes()


def test_output_is_deterministic_and_keeps_conflicts(tmp_path):
    assert run(tmp_path / "a", "--fiscus", str(SAMPLE), "--fiscus", str(LATER)) == 0
    assert run(tmp_path / "b", "--fiscus", str(SAMPLE), "--fiscus", str(LATER)) == 0
    a, b = (tmp_path / "a/fiscus_card_spend.csv").read_bytes(), (tmp_path / "b/fiscus_card_spend.csv").read_bytes()
    assert a == b
    rows = list(csv.DictReader(io.StringIO(a.decode("utf-8"))))
    assert len(rows) == 12  # 11 + the second P-1003; the exact duplicate is not repeated
    assert sorted(r["state"] for r in rows if r["wise_reference"] == "P-1003") == ["conflict", "conflict"]
    assert CARDHOLDER not in a.decode("utf-8")


def test_review_page_shows_card_spend_separately(tmp_path):
    assert run(tmp_path, "--fiscus", str(SAMPLE), command="review") == 0
    html = (tmp_path / "reviews/2026-10/index.html").read_text(encoding="utf-8")
    card = html.split('id="card"')[1].split("</section>")[0]
    assert "258.40" in card and "149.00" in card
    assert "407.40" not in html  # never AUD + USD
    assert ">Not confirmed</span>" in card
    assert "=SUM(A1)" in card and CARDHOLDER not in html
    assert "Legal entity not confirmed <span" in html
    accounting = html.split("Accounting expense lines</h3>")[1].split("</div><div class=\"card\">")[0]
    assert "258.40" not in accounting


def test_review_without_fiscus_says_not_available(tmp_path):
    assert run(tmp_path, command="review") == 0
    html = (tmp_path / "reviews/2026-10/index.html").read_text(encoding="utf-8")
    assert "Not available: no Fiscus export was supplied for this run." in html


def test_invalid_export_stops_the_run(tmp_path):
    bad = export(tmp_path, [{**GOOD, "net_amount": "-1.00"}])
    assert run(tmp_path / "out", "--fiscus", str(bad)) == 1
    assert not (tmp_path / "out").exists()
    assert run(tmp_path / "out2", "--fiscus", str(tmp_path / "missing.csv")) == 2


def test_no_network_is_used(monkeypatch, tmp_path):
    def refuse(*_a, **_k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    p = build(V0, REGISTERS, "2026-10", reconciliation=[FIXTURES / "reconciliation_sample.csv"],
              fiscus_exports=[SAMPLE, LATER], source_categories_path=FIXTURES / "source_categories.csv")
    assert p.card is not None and p.exceptions
    assert run(tmp_path, "--fiscus", str(SAMPLE), command="review") == 0
