"""Reconciliation interface, CSV adapter and classification. Synthetic fixtures only; no live calls."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest

from profit_centres import classify
from profit_centres.__main__ import main
from profit_centres.classify import CashClass
from profit_centres.model import ReconciliationStatus, TransactionType
from profit_centres.sources import cost_review_v0
from profit_centres.sources.reconciliation import COLUMNS, CsvReconciliationSource, ReconciliationSource

FIXTURES = Path(__file__).parent / "fixtures"
V0 = FIXTURES / "cost_review_v0_sample.csv"
REGISTERS = FIXTURES / "registers"
SAMPLE = FIXTURES / "reconciliation_sample.csv"
UPDATE = FIXTURES / "reconciliation_update.csv"


def fetch(*paths):
    txs = []
    for p in paths:
        result = CsvReconciliationSource(p).fetch()
        assert result.errors == []
        txs += result.transactions
    return txs


def classified_all(*paths):
    merged = classify.merge(fetch(*paths))
    return classify.classify(merged, cost_review_v0.load(V0).lines), merged


def classified_by_id(*paths):
    """Convenience lookup. Collapses rows sharing (source_id, state): use classified_all to see every row."""
    rows, merged = classified_all(*paths)
    return {(c.tx.source_id, c.version_state): c for c in rows}, merged


# --- adapter ---

def test_csv_source_satisfies_the_interface():
    source: ReconciliationSource = CsvReconciliationSource(SAMPLE)
    result = source.fetch()
    assert len(result.transactions) == 12
    tx = next(t for t in result.transactions if t.source_id == "P1")
    assert tx.amount == Decimal("1250.00") and isinstance(tx.amount, Decimal)
    assert tx.transaction_type is TransactionType.PAYMENT and tx.status is ReconciliationStatus.RECONCILED
    assert tx.matched[0].document_id == "INV-1101"
    assert tx.source_file == "reconciliation_sample.csv" and tx.source_row == 2 and len(tx.raw_sha256) == 64


def test_fetch_filters_by_entity_and_period():
    source = CsvReconciliationSource(SAMPLE)
    assert {t.entity for t in source.fetch(entity="Geidi Pty Ltd").transactions} == {"Geidi Pty Ltd"}
    assert source.fetch(period="2026-09").transactions == []


def test_invalid_rows_are_reported_not_dropped(tmp_path):
    bad = tmp_path / "bad.csv"
    base = dict.fromkeys(COLUMNS, "")
    base.update(source_system="s", account_ref="a", source_id="1", source_version="1", entity="E", date="2026-10-01",
                direction="out", amount="1.00", currency="AUD", transaction_type="payment", status="reconciled")
    rows = [
        {**base, "source_id": "neg", "amount": "-1.00"},
        {**base, "source_id": "dir", "direction": "sideways"},
        {**base, "source_id": "type", "transaction_type": "gift"},
        {**base, "source_id": "sugg", "status": "suggested"},
        {**base, "source_id": "unrec", "status": "unreconciled", "matched_document_id": "X", "matched_system": "xero",
         "match_method": "m", "match_confidence": "high"},
        {**base, "source_id": "half", "matched_document_id": "X"},
        {**base, "source_id": "", "amount": "1.00"},
    ]
    with bad.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    result = CsvReconciliationSource(bad).fetch()
    text = "\n".join(result.errors)
    assert result.transactions == []
    for expected in ("amount must not be negative", "direction must be in or out", "transaction_type must be one of",
                     "status suggested needs", "unreconciled row cannot carry a match", "a match needs", "source_id is required"):
        assert expected in text, expected


# --- classification ---

@pytest.mark.parametrize("source_id, expected", [
    ("P1", CashClass.PAYMENT),
    ("FEE-P1", CashClass.POTENTIAL_EXPENSE),
    ("P2", CashClass.POTENTIAL_EXPENSE),
    ("P3", CashClass.UNCERTAIN_MATCH),
    ("P4", CashClass.EXCEPTION),
    ("T1", CashClass.TRANSFER),
    ("C1", CashClass.TRANSFER),
    ("R1", CashClass.CREDIT),
    ("X1", CashClass.EXCLUDED_BY_SOURCE),
    ("O1", CashClass.EXCEPTION),
    ("FEE-P9", CashClass.EXCEPTION),
])
def test_every_line_gets_an_explicit_class(source_id, expected):
    by_id, _ = classified_by_id(SAMPLE)
    c = by_id[(source_id, "current")]
    assert c.cash_class is expected
    assert c.reason


def test_payment_links_to_the_ledger_line_it_pays():
    by_id, _ = classified_by_id(SAMPLE)
    ledger_line = next(l for l in cost_review_v0.load(V0).lines if l.source_id == "INV-1101")
    assert by_id[("P1", "current")].ledger_line_ids == (ledger_line.line_id,)


def test_no_bank_line_becomes_an_expense_and_uncertain_lines_reach_the_exception_queue():
    by_id, _ = classified_by_id(SAMPLE)
    items = classify.exceptions(list(by_id.values()), "2026-10")
    flagged = {key.split(":")[-1] for e in items for key in e.line_ids}
    assert {"FEE-P1", "P2", "P3", "P4", "O1", "FEE-P9"} <= flagged
    assert not {"P1", "T1", "C1", "R1", "X1"} & flagged


# --- duplicates and repeated imports ---

def test_importing_the_same_file_twice_changes_nothing():
    once = classify.merge(fetch(SAMPLE))
    twice = classify.merge(fetch(SAMPLE, SAMPLE))
    assert [t.key for t in twice.current] == [t.key for t in once.current]
    assert twice.duplicates_ignored == 12
    assert twice.superseded == [] and twice.conflicts == []


def test_newer_version_supersedes_and_the_old_one_is_kept():
    by_id, merged = classified_by_id(SAMPLE, UPDATE)
    assert by_id[("P4", "current")].cash_class is CashClass.PAYMENT
    assert by_id[("P4", "superseded")].cash_class is None
    assert merged.duplicates_ignored == 1  # P2 appears in both files unchanged


def test_same_version_with_different_content_is_a_conflict_not_a_guess():
    by_id, merged = classified_by_id(SAMPLE, UPDATE)
    p5 = [c for c in by_id.values() if c.tx.source_id == "P5"]
    assert ("P5", "current") not in by_id
    assert len(merged.conflicts) == 2
    assert all(c.cash_class is CashClass.EXCEPTION for c in p5)


RESOLUTION = FIXTURES / "reconciliation_resolution.csv"


def test_conflicting_amounts_are_never_summed_or_chosen():
    rows, merged = classified_all(SAMPLE, UPDATE)
    summary = classify.summary_markdown(rows, merged)
    # Without P5 the current AUD exceptions are O1 7.00 and FEE-P9 1.00. With P5 summed it would be 113.00.
    assert "| exception | 2 | AUD 8.00 |" in summary
    for wrong in ("105.00", "113.00", "AUD 50.00", "AUD 55.00"):
        assert wrong not in summary, wrong
    assert "| Unresolved conflicts (transactions) | 1 |" in summary
    assert "| Conflicting records behind them | 2 |" in summary
    assert all(c.tx.source_id != "P5" for c in rows if c.version_state == "current")


def test_each_conflict_is_one_exception_naming_every_copy():
    rows, _ = classified_all(SAMPLE, UPDATE)
    items = [e for e in classify.exceptions(rows, "2026-10") if "source_version" in e.reason]
    assert len(items) == 1
    item = items[0]
    assert item.line_ids == ("synthetic-recon:acct-A:P5",)
    assert "version 1, 2 copies" in item.reason
    assert "reconciliation_sample.csv:13" in item.information_needed
    assert "reconciliation_update.csv:4" in item.information_needed


def test_conflict_keeps_both_records_with_provenance(tmp_path):
    assert run(tmp_path, SAMPLE, UPDATE) == 0
    with (tmp_path / "reconciliation_classification.csv").open(encoding="utf-8") as fh:
        p5 = [r for r in csv.DictReader(fh) if r["source_id"] == "P5"]
    assert sorted(r["amount"] for r in p5) == ["50.00", "55.00"]
    assert {r["version_state"] for r in p5} == {"conflict"}
    assert {r["source_file"] for r in p5} == {"reconciliation_sample.csv", "reconciliation_update.csv"}
    assert all(r["source_version"] == "1" and len(r["raw_sha256"]) == 64 for r in p5)


def test_a_newer_version_from_the_source_resolves_a_conflict():
    rows, merged = classified_all(SAMPLE, UPDATE, RESOLUTION)
    assert merged.conflicts == []
    [current] = [c for c in rows if c.tx.source_id == "P5" and c.version_state == "current"]
    assert current.tx.amount == Decimal("55.00") and current.tx.source_version == "2"
    old = [c for c in rows if c.tx.source_id == "P5" and c.version_state == "superseded"]
    assert sorted(c.tx.amount for c in old) == [Decimal("50.00"), Decimal("55.00")]  # history kept


def test_older_versions_under_a_conflict_are_superseded_not_conflicts(tmp_path):
    older = tmp_path / "older.csv"
    lines = SAMPLE.read_text(encoding="utf-8").splitlines()
    p5_v0 = next(l for l in lines if ",P5,1," in l).replace(",P5,1,", ",P5,0,").replace("50.00", "48.00")
    older.write_text(lines[0] + "\n" + p5_v0 + "\n", encoding="utf-8")
    merged = classify.merge(fetch(older, SAMPLE, UPDATE))
    assert [t.source_version for t in merged.conflicts] == ["1", "1"]
    assert [t.amount for t in merged.superseded if t.source_id == "P5"] == [Decimal("48.00")]


def test_fee_on_a_conflicting_payment_says_so(tmp_path):
    fee = tmp_path / "fee.csv"
    lines = UPDATE.read_text(encoding="utf-8").splitlines()
    fee.write_text(lines[0] + "\nsynthetic-recon,acct-A,FEE-P5,1,Geidi IT Services,2026-10-19,out,0.50,AUD,fee,"
                   "reconciled,Wise,fee for P5,P5,,,,,,synthetic\n", encoding="utf-8")
    by_id, _ = classified_by_id(SAMPLE, UPDATE, fee)
    assert by_id[("FEE-P5", "current")].reason == "fee whose payment is in conflict"


def test_identical_duplicate_across_files_counts_once_in_totals():
    rows, merged = classified_all(SAMPLE, UPDATE)
    summary = classify.summary_markdown(rows, merged)
    assert "| potential_expense | 2 | AUD 22.49 |" in summary  # P2 19.99 once, plus FEE-P1 2.50


def test_import_order_does_not_change_the_result():
    a = classify.merge(fetch(SAMPLE, UPDATE))
    b = classify.merge(fetch(UPDATE, SAMPLE))
    assert [t.raw_sha256 for t in a.current] == [t.raw_sha256 for t in b.current]
    assert sorted(t.raw_sha256 for t in a.superseded) == sorted(t.raw_sha256 for t in b.superseded)


# --- end to end ---

def run(out: Path, *recon: Path) -> int:
    args = ["--registers", str(REGISTERS), "run", "--v0", str(V0), "--period", "2026-10", "--out", str(out)]
    for p in recon:
        args += ["--reconciliation", str(p)]
    return main(args)


def test_run_writes_every_row_to_the_audit_file(tmp_path):
    assert run(tmp_path, SAMPLE, UPDATE) == 0
    with (tmp_path / "reconciliation_classification.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 14  # 11 current + 1 superseded + 2 conflicting; the exact duplicate is counted, not repeated
    assert {r["version_state"] for r in rows} == {"current", "superseded", "conflict"}
    summary = (tmp_path / "reconciliation_summary.md").read_text(encoding="utf-8")
    assert "| Exact duplicate rows ignored | 1 |" in summary

    with (tmp_path / "expense_ledger.csv").open(encoding="utf-8") as fh:
        assert len(list(csv.DictReader(fh))) == 7  # bank lines never enter the ledger


def test_repeated_run_with_overlapping_imports_is_byte_identical(tmp_path):
    assert run(tmp_path / "a", SAMPLE, UPDATE) == 0
    assert run(tmp_path / "b", SAMPLE, UPDATE, SAMPLE) == 0
    for name in ("reconciliation_classification.csv", "exception_queue.csv", "approval_pack_2026-10.md"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name


def test_run_stops_on_an_invalid_import(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text(SAMPLE.read_text(encoding="utf-8").replace("1250.00", "-1250.00"), encoding="utf-8")
    assert run(tmp_path / "out", bad) == 1
    assert not (tmp_path / "out").exists()
