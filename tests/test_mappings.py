"""Business Unit → centre mapping register. Synthetic fixtures only; no live calls."""

from __future__ import annotations

import csv
import shutil
from datetime import date
from pathlib import Path

import pytest

from profit_centres import classify, mappings
from profit_centres.__main__ import main
from profit_centres.mappings import MappingStatus
from profit_centres.model import BusinessUnitMapping, ExceptionCategory
from profit_centres.sources import cost_review_v0
from profit_centres.sources.reconciliation import CsvReconciliationSource

FIXTURES = Path(__file__).parent / "fixtures"
REGISTERS = FIXTURES / "registers"
V0 = FIXTURES / "cost_review_v0_sample.csv"
BU_IMPORT = FIXTURES / "reconciliation_bu.csv"
SNAPSHOT = FIXTURES / "source_categories.csv"
HEADER = ",".join(mappings.COLUMNS) + "\n"


def known():
    snapshot, errors = mappings.load_source_categories(SNAPSHOT)
    assert errors == []
    return snapshot


def register(tmp_path, body: str) -> Path:
    path = tmp_path / "business_unit_mappings.csv"
    path.write_text(HEADER + body, encoding="utf-8")
    return path


def resolved(snapshot=None):
    loaded, errors = mappings.load_mappings(REGISTERS / "business_unit_mappings.csv", snapshot)
    assert errors == []
    merged = classify.merge(CsvReconciliationSource(BU_IMPORT).fetch().transactions)
    rows = classify.classify(merged, cost_review_v0.load(V0).lines)
    resolutions = mappings.resolve_bank_lines(rows, loaded, snapshot)
    return rows, {c.tx.source_id: resolutions.get(c.tx.raw_sha256) for c in rows}, resolutions


# --- the register ---

def test_production_register_is_header_only_and_valid():
    path = Path(__file__).parents[1] / "registers" / "business_unit_mappings.csv"
    assert path.read_text(encoding="utf-8").strip() == ",".join(mappings.COLUMNS)
    assert mappings.load_mappings(path) == ([], [])


def test_fixture_register_is_valid_against_the_snapshot():
    loaded, errors = mappings.load_mappings(REGISTERS / "business_unit_mappings.csv", known())
    assert errors == []
    assert {m.status for m in loaded} == {"approved", "proposed", "rejected"}


def test_validation_catches_every_problem(tmp_path):
    path = register(tmp_path,
        ",IT,CC-1,2026-07-01,,approved,ev,f@x.test\n"                     # missing source_system
        "s,IT,CC-1,07/01/2026,,approved,ev,f@x.test\n"                   # bad date
        "s,IT,CC-1,2026-07-01,2026-06-01,approved,ev,f@x.test\n"         # end before start
        "s,Sales,,2026-07-01,,approved,ev,f@x.test\n"                     # no centre
        "s,Ops,CC-2,2026-07-01,,approved,,\n"                             # approved without evidence or approver
        "s,Finance,CC-3,2026-07-01,,maybe,ev,\n"                          # bad status
        "s,Unknown,CC-4,2026-07-01,,approved,ev,f@x.test\n"               # Unknown never mapped
        "s,unknown,CC-4,2026-07-01,,proposed,ev,\n"                       # nor proposed, any case
        "s,Legal,CC-5,2026-07-01,,proposed,ev,\n"                         # not in the source list
        "s,Admin,CC-6,2026-07-01,,approved,ev,f@x.test\n"
        "s,Admin,CC-6,2026-07-01,,approved,ev,f@x.test\n"                 # exact duplicate
        "s,Marketing,CC-7,2026-07-01,2026-12-31,approved,ev,f@x.test\n"
        "s,marketing,CC-8,2026-10-01,,approved,ev,f@x.test\n"            # overlapping approved, case-insensitive
        "s,IT,CC-9,2026-07-01,,proposed,ev,\n"
        "s,IT,CC-10,2026-08-01,,proposed,ev,\n")                          # overlapping proposed
    snapshot = {"s": {"it", "sales", "ops", "finance", "unknown", "admin", "marketing"}}
    loaded, errors = mappings.load_mappings(path, snapshot)
    text = "\n".join(errors)
    for expected in ("source_system is required", "Invalid isoformat", "effective_to is before effective_from",
                     "centre_ref is required when status is approved", "evidence is required for an approved",
                     "approved_by is required for an approved", "status must be one of",
                     "\"Unknown\" is the source's parked state", "'Legal' is not in s's Business Unit list",
                     "duplicate of row 11", "overlapping approved mappings for s 'marketing'",
                     "overlapping proposed mappings for s 'it'"):
        assert expected in text, expected
    assert text.count("is never mapped") == 2


def test_rejected_unknown_row_and_proposal_beside_approval_are_allowed(tmp_path):
    path = register(tmp_path,
        "s,Unknown,,2026-07-01,,rejected,Finance said no,\n"
        "s,IT,CC-1,2026-07-01,,approved,ev,f@x.test\n"
        "s,IT,CC-2,2026-10-01,,proposed,ev,\n")
    loaded, errors = mappings.load_mappings(path)
    assert errors == [] and len(loaded) == 3


def test_snapshot_needs_both_columns(tmp_path):
    path = tmp_path / "snap.csv"
    path.write_text("source_system,business_unit\ns,\n", encoding="utf-8")
    assert "are required" in mappings.load_source_categories(path)[1][0]


# --- resolution ---

def test_each_state_is_kept_distinct():
    _, by_id, _ = resolved(known())
    expected = {
        "B1": (MappingStatus.MAPPED, "CC-TEST-IT"),
        "B2": (MappingStatus.PROPOSAL_ONLY, ""),
        "B3": (MappingStatus.MAPPED, "CC-TEST-SALES-OLD"),   # September: the old mapping
        "B4": (MappingStatus.MAPPED, "CC-TEST-SALES"),       # October: the new one
        "B5": (MappingStatus.UNCATEGORISED, ""),
        "B6": (MappingStatus.UNKNOWN_AT_SOURCE, ""),
        "B7": (MappingStatus.NOT_IN_SOURCE_LIST, ""),
        "B8": (MappingStatus.UNMAPPED, ""),
        "B9": (MappingStatus.UNMAPPED, ""),                  # only a rejected mapping
    }
    for source_id, (status, centre) in expected.items():
        assert (by_id[source_id].status, by_id[source_id].centre_ref) == (status, centre), source_id
    assert by_id["B10"] is None  # transfers are not mapped


def test_without_a_snapshot_an_unlisted_unit_is_just_unmapped():
    _, by_id, _ = resolved(None)
    assert by_id["B7"].status is MappingStatus.UNMAPPED


def test_unknown_is_never_mapped_even_if_a_mapping_slips_in():
    tx = next(t for t in CsvReconciliationSource(BU_IMPORT).fetch().transactions if t.source_id == "B6")
    rogue = BusinessUnitMapping("synthetic-recon", "Unknown", "CC-ROGUE", date(2026, 1, 1), None, "approved", "ev", "x")
    assert mappings.resolve(tx, [rogue], None).status is MappingStatus.UNKNOWN_AT_SOURCE


def test_two_approved_mappings_in_force_are_ambiguous_not_guessed():
    tx = next(t for t in CsvReconciliationSource(BU_IMPORT).fetch().transactions if t.source_id == "B1")
    two = [BusinessUnitMapping("synthetic-recon", "IT", c, date(2026, 1, 1), None, "approved", "ev", "x") for c in ("A", "B")]
    result = mappings.resolve(tx, two, None)
    assert result.status is MappingStatus.AMBIGUOUS and result.centre_ref == ""


def test_unmapped_and_unclear_lines_reach_the_exception_queue():
    rows, _, resolutions = resolved(known())
    items = mappings.exceptions(rows, resolutions, "2026-10")
    assert {x.category for x in items} == {ExceptionCategory.BUSINESS_UNIT_MAPPING}
    reasons = {x.reason: x.line_ids for x in items}
    assert reasons["no Business Unit at the source (uncategorised)"] == ("synthetic-recon:acct-C:B5",)
    assert reasons["parked as \"Unknown\" at the source"] == ("synthetic-recon:acct-C:B6",)
    assert reasons["mapping is proposed, not approved by Finance"] == ("synthetic-recon:acct-C:B2",)
    assert reasons["Business Unit is not in the source's list snapshot"] == ("synthetic-recon:acct-C:B7",)
    flagged = {ref for x in items for ref in x.line_ids}
    assert not flagged & {"synthetic-recon:acct-C:B1", "synthetic-recon:acct-C:B3", "synthetic-recon:acct-C:B4"}


# --- pipeline ---

def run(tmp_path, registers=REGISTERS, *extra) -> int:
    return main(["--registers", str(registers), "run", "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path),
                 "--reconciliation", str(BU_IMPORT), *extra])


def test_run_records_mapping_in_the_audit_file(tmp_path):
    assert run(tmp_path, REGISTERS, "--source-categories", str(SNAPSHOT)) == 0
    with (tmp_path / "reconciliation_classification.csv").open(encoding="utf-8") as fh:
        rows = {r["source_id"]: r for r in csv.DictReader(fh)}
    assert (rows["B1"]["mapping_status"], rows["B1"]["centre_ref"]) == ("mapped", "CC-TEST-IT")
    assert rows["B6"]["mapping_status"] == "unknown_at_source" and rows["B6"]["centre_ref"] == ""
    assert rows["B10"]["mapping_status"] == ""
    with (tmp_path / "exception_queue.csv").open(encoding="utf-8") as fh:
        categories = {r["category"] for r in csv.DictReader(fh)}
    assert {"business_unit_mapping", "ownership"} <= categories  # unmapped and unowned stay separate


def test_run_stops_on_a_bad_mapping_register(tmp_path):
    registers = tmp_path / "registers"
    shutil.copytree(REGISTERS, registers)
    with (registers / "business_unit_mappings.csv").open("a", encoding="utf-8") as fh:
        fh.write("synthetic-recon,Unknown,CC-X,2026-07-01,,approved,ev,f@example.test\n")
    assert run(tmp_path / "out", registers) == 1
    assert not (tmp_path / "out").exists()


def test_run_stops_on_a_bad_snapshot(tmp_path):
    bad = tmp_path / "snap.csv"
    bad.write_text("source_system,business_unit\n,IT\n", encoding="utf-8")
    assert run(tmp_path / "out", REGISTERS, "--source-categories", str(bad)) == 1


@pytest.mark.parametrize("snapshot, code", [(SNAPSHOT, 0), (None, 0)])
def test_validate_with_and_without_a_snapshot(snapshot, code):
    args = ["--registers", str(REGISTERS), "validate"]
    if snapshot:
        args += ["--source-categories", str(snapshot)]
    assert main(args) == code
