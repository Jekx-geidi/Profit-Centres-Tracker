"""Fixture-based tests. No live calls."""

from __future__ import annotations

import csv
import json
import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from profit_centres import approvals, owners, revenue
from profit_centres.__main__ import main
from profit_centres._io import RowError
from profit_centres.allocations import split
from profit_centres.model import RevenueLink, make_line_id
from profit_centres.sources import SourceBlocked, cost_review_v0, cw_mirror, entra, fiscus, xero

FIXTURES = Path(__file__).parent / "fixtures"
V0 = FIXTURES / "cost_review_v0_sample.csv"
REGISTERS = FIXTURES / "registers"


@pytest.fixture
def loaded():
    return cost_review_v0.load(V0)


def by_source(lines, source_id, index=1):
    return next(l for l in lines if l.source_id == source_id and l.line_index == index)


# --- 1.2 / 1.3: model and v0 loader ---

def test_line_id_is_stable_and_independent_of_row_order(tmp_path, loaded):
    assert make_line_id("xero", "E", "INV-1", 1) == make_line_id("xero", "E", "INV-1", 1)
    assert make_line_id("xero", "E", "INV-1", 1) != make_line_id("xero", "E", "INV-1", 2)

    rows = V0.read_text(encoding="utf-8").splitlines()
    reversed_file = tmp_path / "reversed.csv"
    reversed_file.write_text("\n".join([rows[0], *reversed(rows[1:])]) + "\n", encoding="utf-8")
    assert [l.line_id for l in cost_review_v0.load(reversed_file).lines] == [l.line_id for l in loaded.lines]


def test_withholding_tax_is_held_on_the_bill_not_counted_as_spend(loaded):
    assert all(l.account_code != cost_review_v0.WITHHOLDING_TAX_ACCOUNT for l in loaded.lines)
    contractor = by_source(loaded.lines, "B-77")
    assert contractor.amount == Decimal("10000.00")
    assert contractor.withholding_tax == Decimal("-200.00")


def test_orphan_withholding_tax_goes_to_exceptions(loaded):
    assert [e.subject for e in loaded.exceptions] == ["Geidi Pty Ltd / B-78"]


def test_every_line_carries_its_source(loaded):
    assert len(loaded.lines) == 7
    assert all(l.source_system == "xero" and l.source_id for l in loaded.lines)


def test_duplicate_source_line_is_rejected(tmp_path):
    rows = V0.read_text(encoding="utf-8").splitlines()
    dup = tmp_path / "dup.csv"
    dup.write_text("\n".join([rows[0], rows[1], rows[1]]) + "\n", encoding="utf-8")
    with pytest.raises(RowError, match="duplicate line"):
        cost_review_v0.load(dup)


def test_missing_column_is_reported(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("entity,invoice_id\nX,1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing columns"):
        cost_review_v0.load(bad)


# --- 2.1 / 2.2: owners ---

def test_owner_register_validation(tmp_path):
    reg = tmp_path / "owners.csv"
    reg.write_text(
        "subject,entity,owner_upn,centre_ref,evidence,confidence,effective_from,effective_to,assigned_by\n"
        "A,,not-an-upn,,ev,high,2026-01-01,,x\n"
        "B,,b@x.test,,,certain,2026-01-01,,x\n"
        "C,,c@x.test,,ev,high,2026-06-01,2026-01-01,x\n"
        "D,,d@x.test,,ev,high,2026-01-01,,x\n"
        "D,,e@x.test,,ev,high,2026-03-01,,x\n",
        encoding="utf-8",
    )
    valid, errors = owners.load_owners(reg)
    text = "\n".join(errors)
    assert "not a UPN" in text
    assert "evidence is required" in text
    assert "confidence must be one of" in text
    assert "effective_to is before effective_from" in text
    assert "overlapping owners for 'd'" in text
    assert {o.subject for o in valid} == {"D"}


def test_apply_owners_raises_unowned_and_low_confidence(loaded):
    owner_list, errors = owners.load_owners(REGISTERS / "owners.csv")
    assert errors == []
    owned, exceptions = owners.apply_owners(loaded.lines, owner_list, "2026-10")
    reasons = {(e.subject, e.reason) for e in exceptions}
    assert ("Unowned Supplier @ Geidi Pty Ltd", "no owner in registers/owners.csv") in reasons
    assert ("Sample Licences @ Geidi IT Services", "owner assignment is low confidence") in reasons
    assert len(owned) == 6


def test_entity_specific_owner_beats_all_entities_owner(loaded):
    line = by_source(loaded.lines, "INV-1101")
    general = owners.OwnerAssignment("Example Cloud", "", "a@x.test", "ev", "high", date(2026, 1, 1), None, "x")
    specific = owners.OwnerAssignment("Example Cloud", "Geidi IT Services", "b@x.test", "ev", "high", date(2026, 1, 1), None, "x")
    owned, exceptions = owners.apply_owners([line], [general, specific], "2026-10")
    assert owned[line.line_id].owner_upn == "b@x.test"
    assert exceptions == []


# --- 4.1 / 4.2: approval rules ---

@pytest.fixture
def rules():
    rule_list, errors = approvals.load_rules(REGISTERS / "approval_rules.csv")
    assert errors == []
    return rule_list


def test_rule_auto_approves_within_tolerance(loaded, rules):
    result = approvals.evaluate(by_source(loaded.lines, "INV-1101"), "alex@example.test", rules)
    assert result.rule.rule_id == "R-001"  # 1250 <= 1200 * 1.05


def test_rule_never_covers_an_increase_beyond_tolerance(loaded, rules):
    line = by_source(loaded.lines, "INV-1101")
    tight = [r.__class__(**{**r.__dict__, "tolerance_pct": Decimal("2")}) for r in rules]
    result = approvals.evaluate(line, "alex@example.test", tight)
    assert result.rule is None
    assert "above R-001 ceiling" in result.note


def test_rule_never_covers_another_owner_or_a_revoked_window(loaded, rules):
    assert approvals.evaluate(by_source(loaded.lines, "INV-1101"), "someone@example.test", rules).rule is None
    assert approvals.evaluate(by_source(loaded.lines, "INV-1102"), "sam@example.test", rules).rule is None  # revoked 2026-10-01


def test_rule_never_auto_approves_a_credit(loaded, rules):
    result = approvals.evaluate(by_source(loaded.lines, "INV-1103"), "alex@example.test", rules)
    assert result.rule is None and "credit" in result.note


def test_rule_validation(tmp_path):
    reg = tmp_path / "rules.csv"
    reg.write_text(
        ",".join(approvals.COLUMNS) + "\n"
        "R1,a@x.test,S,,100,AUD,5,2026-01-01,2026-06-30,a@x.test,\n"
        "R1,a@x.test,S,,100,AUD,5,2026-01-01,2026-06-30,a@x.test,\n"
        "R2,a@x.test,S,,-1,AUD,5,2026-01-01,2026-06-30,a@x.test,\n"
        "R3,a@x.test,S,,100,AUD,5,2026-06-30,2026-01-01,a@x.test,\n",
        encoding="utf-8",
    )
    valid, errors = approvals.load_rules(reg)
    text = "\n".join(errors)
    assert "duplicate rule_id" in text and "max_amount must be positive" in text and "valid_to is before" in text
    assert [r.rule_id for r in valid] == ["R1"]


def test_pack_is_one_section_per_owner(loaded, rules):
    owner_list, _ = owners.load_owners(REGISTERS / "owners.csv")
    owned, _ = owners.apply_owners(loaded.lines, owner_list, "2026-10")
    pack = approvals.build_pack("2026-10", loaded.lines, owned, rules, "2026-09")
    assert pack.count("## alex@example.test") == 1
    assert pack.count("## sam@example.test") == 1
    assert "| R-001 |" in pack
    assert "| Example Cloud | Geidi IT Services | AUD | 1200.00 | 1220.00 |" in pack
    assert "## Unowned" in pack


# --- allocations ---

def test_split_sums_exactly_and_documents_rounding():
    shares = split(Decimal("100.00"), "device count", {"A": Decimal(1), "B": Decimal(1), "C": Decimal(1)})
    assert sum(s.amount for s in shares) == Decimal("100.00")
    assert [s.amount for s in shares] == [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")]


def test_split_handles_credits_and_refuses_undocumented_basis():
    assert sum(s.amount for s in split(Decimal("-10.00"), "seats", {"A": Decimal(2), "B": Decimal(1)})) == Decimal("-10.00")
    with pytest.raises(ValueError, match="named driver"):
        split(Decimal("10"), "", {"A": Decimal(1)})
    with pytest.raises(ValueError, match="zero total"):
        split(Decimal("10"), "seats", {"A": Decimal(0)})


# --- revenue links ---

def test_only_direct_or_procurement_links_with_evidence_are_hard():
    base = dict(cost_line_id="el_1", revenue_source="xero", revenue_source_id="INV-9", customer_key="C1", confidence="high", evidence="shared ID")
    assert RevenueLink(**base, method="direct_id").is_hard
    assert not RevenueLink(**base, method="manual").is_hard
    assert not RevenueLink(**{**base, "evidence": ""}, method="direct_id").is_hard


def test_in_scope_line_with_only_a_candidate_link_stays_an_exception(loaded):
    line = by_source(loaded.lines, "INV-1102")
    links = [RevenueLink(line.line_id, "cw", "AGR-1", "C1", "manual", "medium", "name match")]
    exceptions = revenue.unlinked(loaded.lines, links, {"Sample Licences"}, "2026-10")
    assert {e.reason for e in exceptions} == {"only a candidate (non-hard) revenue link", "no revenue link"}


# --- blocked sources fail loudly ---

@pytest.mark.parametrize("call", [xero.load_bills, cw_mirror.load_agreement_additions, entra.load_subscribed_skus, fiscus.load])
def test_blocked_sources_refuse_to_run(call):
    with pytest.raises(SourceBlocked):
        call()


# --- 1.4 / 5.3: end to end ---

def run(out: Path) -> int:
    return main(["--registers", str(REGISTERS), "run", "--v0", str(V0), "--period", "2026-10",
                 "--out", str(out), "--baseline-start", "2025-10-01"])


def test_run_is_byte_identical_on_rerun(tmp_path):
    assert run(tmp_path / "a") == 0
    assert run(tmp_path / "b") == 0
    for name in ("expense_ledger.csv", "supplier_accounts.csv", "coverage.md", "exception_queue.csv",
                 "revenue_link_status.csv", "approval_pack_2026-10.md"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name


def test_run_outputs_reconcile_and_record_a_manifest(tmp_path):
    assert run(tmp_path) == 0
    with (tmp_path / "expense_ledger.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 7
    assert sum(Decimal(r["amount"]) for r in rows if r["currency"] == "AUD") == Decimal("2860.00")

    coverage = (tmp_path / "coverage.md").read_text(encoding="utf-8")
    assert "No lines from 2025-10-01 to 2026-10-10" in coverage

    manifest = json.loads((tmp_path / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["live_system_calls"] == []
    assert set(manifest["inputs"]) == {"cost_review_v0", "owners", "approval_rules", "revenue_links", "approval_decisions_2026-10",
                                       "business_unit_mappings", "fiscus_balance_entities"}
    assert "expense_ledger.csv" in manifest["outputs"]


def test_run_stops_on_register_errors(tmp_path):
    registers = tmp_path / "registers"
    shutil.copytree(REGISTERS, registers)
    with (registers / "owners.csv").open("a", encoding="utf-8") as fh:
        fh.write("Bad,,nope,,ev,high,2026-01-01,,x\n")
    code = main(["--registers", str(registers), "run", "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path / "out")])
    assert code == 1
    assert not (tmp_path / "out").exists()


def test_shipped_registers_are_valid():
    assert main(["--registers", str(Path(__file__).parents[1] / "registers"), "validate"]) == 0
