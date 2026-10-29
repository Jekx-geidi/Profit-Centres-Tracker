"""Approval-decision register, plus edge cases for periods, baselines and rules. No live calls."""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

import pytest

from profit_centres import approvals, decisions, ledger, owners
from profit_centres.__main__ import main
from profit_centres._io import parse_period
from profit_centres.sources import cost_review_v0

FIXTURES = Path(__file__).parent / "fixtures"
V0 = FIXTURES / "cost_review_v0_sample.csv"
REGISTERS = FIXTURES / "registers"
HEADER = ",".join(decisions.COLUMNS) + "\n"
CONTRACTOR = "el_948c24784f6542d0"
LICENCES = "el_ccd603c7c53712c5"


def write_decisions(directory: Path, name: str, body: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(HEADER + body, encoding="utf-8")
    return path


def test_fixture_register_is_valid_and_latest_decision_wins():
    found, errors = decisions.load_decisions(REGISTERS / "approvals", {"R-001", "R-002"})
    assert errors == []
    assert len(found) == 3  # the earlier "queried" row is kept
    latest = decisions.effective(found)
    assert latest[("2026-10", CONTRACTOR)].decision == "approved"
    assert [d.decision for d in found if d.line_id == CONTRACTOR] == ["queried", "approved"]


def test_decision_validation(tmp_path):
    write_decisions(tmp_path, "2026-10.csv",
        "2026-10,el_1,a@x.test,approved,,2026-11-01T09:00:00+08:00,plane,\n"
        "2026-10,el_1,a@x.test,approved,,2026-11-01T09:00:00+08:00,plane,\n"        # exact duplicate
        "2026-10,el_2,a@x.test,approved,,2026-11-01T09:00:00+08:00,plane,\n"
        "2026-10,el_2,a@x.test,rejected,,2026-11-01T09:00:00+08:00,plane,\n"        # same line, same time
        "2026-09,el_3,a@x.test,approved,,2026-11-02T09:00:00+08:00,plane,\n"        # wrong period for file
        "2026-10,el_4,a@x.test,maybe,,2026-11-02T09:00:00+08:00,plane,\n"           # bad decision
        "2026-10,el_5,a@x.test,approved,,2026-11-02T09:00:00,plane,\n"              # no UTC offset
        "2026-10,el_6,a@x.test,auto-approved-by-rule,,2026-11-02T09:00:00+08:00,plane,\n"   # no rule_id
        "2026-10,el_7,a@x.test,auto-approved-by-rule,R-9,2026-11-02T09:00:00+08:00,plane,\n"  # unknown rule
        "2026-10,el_8,a@x.test,approved,R-001,2026-11-02T09:00:00+08:00,plane,\n"   # rule on a human decision
        "2026-10,el_9,a@x.test,approved,,2026-10-30T09:00:00+08:00,plane,\n"        # out of order
    )
    write_decisions(tmp_path, "October.csv", "")
    found, errors = decisions.load_decisions(tmp_path, {"R-001"})
    text = "\n".join(errors)
    for expected in ("duplicate of row 2", "same line, same decided_at", "does not match the file",
                     "decision must be one of", "needs a UTC offset", "needs the rule_id",
                     "R-9 is not in approval_rules.csv", "rule_id is only for", "append new decisions at the end",
                     "October.csv: file name must be"):
        assert expected in text, expected
    assert [d.line_id for d in found] == ["el_1", "el_2"]


def test_append_only_check(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    shutil.copytree(REGISTERS / "approvals", before)
    shutil.copytree(REGISTERS / "approvals", after)
    with (after / "2026-10.csv").open("a", encoding="utf-8") as fh:
        fh.write(f"2026-10,{LICENCES},sam@example.test,queried,,2026-11-04T09:00:00+08:00,plane-comment,\n")
    assert decisions.check_append_only(before, after) == []

    rows = (after / "2026-10.csv").read_text(encoding="utf-8").splitlines()
    (after / "2026-10.csv").write_text("\n".join([rows[0], *rows[2:]]) + "\n", encoding="utf-8")
    assert "existing row changed or removed" in decisions.check_append_only(before, after)[0]

    (after / "2026-10.csv").unlink()
    assert "removed" in decisions.check_append_only(before, after)[0]


def test_validate_cli_rejects_edited_history(tmp_path):
    previous = tmp_path / "previous"
    current = tmp_path / "current"
    shutil.copytree(REGISTERS, previous)
    shutil.copytree(REGISTERS, current)
    path = current / "approvals" / "2026-10.csv"
    path.write_text(path.read_text(encoding="utf-8").replace(",queried,", ",approved,"), encoding="utf-8")
    assert main(["--registers", str(current), "validate", "--previous-registers", str(previous)]) == 1
    assert main(["--registers", str(previous), "validate", "--previous-registers", str(previous)]) == 0


def test_decisions_checked_against_the_ledger(tmp_path):
    loaded = cost_review_v0.load(V0)
    owner_list, _ = owners.load_owners(REGISTERS / "owners.csv")
    owned, _ = owners.apply_owners(loaded.lines, owner_list, "2026-10")
    write_decisions(tmp_path, "2026-10.csv",
        f"2026-10,el_gone,alex@example.test,approved,,2026-11-01T09:00:00+08:00,plane,\n"
        f"2026-10,{LICENCES},alex@example.test,approved,,2026-11-01T10:00:00+08:00,plane,\n"
        f"2026-10,el_d84cd7e2b6a6c7f4,alex@example.test,approved,,2026-11-01T11:00:00+08:00,plane,\n")
    write_decisions(tmp_path, "2026-09.csv",
        f"2026-09,{CONTRACTOR},alex@example.test,approved,,2026-10-01T09:00:00+08:00,plane,\n")
    found, errors = decisions.load_decisions(tmp_path)
    assert errors == []
    rules, _ = approvals.load_rules(REGISTERS / "approval_rules.csv")
    errors, exceptions = decisions.check_against_ledger(found, loaded.lines, owned, rules)
    assert len(errors) == 1 and "not in 2026-09" in errors[0]
    reasons = {e.reason: e.line_ids for e in exceptions}
    assert reasons["decision refers to a line that is not in this ledger"] == ("el_d84cd7e2b6a6c7f4", "el_gone")
    assert reasons["decision recorded by someone who is not the line's accountable owner"] == (LICENCES,)


def _rule_decision_issues(tmp_path, line_id, owner, rule_id):
    loaded = cost_review_v0.load(V0)
    owner_list, _ = owners.load_owners(REGISTERS / "owners.csv")
    owned, _ = owners.apply_owners(loaded.lines, owner_list, "2026-10")
    rules, _ = approvals.load_rules(REGISTERS / "approval_rules.csv")
    write_decisions(tmp_path, "2026-10.csv",
                    f"2026-10,{line_id},{owner},auto-approved-by-rule,{rule_id},2026-11-01T09:00:00+08:00,manual-entry,\n")
    found, errors = decisions.load_decisions(tmp_path, {r.rule_id for r in rules})
    assert errors == []
    errors, exceptions = decisions.check_against_ledger(found, loaded.lines, owned, rules)
    assert errors == []
    return [e.reason for e in exceptions]


def test_rule_decision_citing_a_revoked_rule_is_raised(tmp_path):
    # Sample Licences line dated 2026-10-05; R-002 was revoked 2026-10-01.
    reasons = _rule_decision_issues(tmp_path, "el_9d7c1c168e72deda", "sam@example.test", "R-002")
    assert len(reasons) == 1 and reasons[0].startswith("decision cites a standing rule that does not cover")


def test_rule_decision_citing_another_owners_rule_is_raised(tmp_path):
    # Demo Contractor is alex's, but R-001 covers Example Cloud only.
    reasons = _rule_decision_issues(tmp_path, CONTRACTOR, "alex@example.test", "R-001")
    assert len(reasons) == 1 and "does not cover" in reasons[0]


def test_rule_decision_citing_the_covering_rule_is_accepted(tmp_path):
    loaded = cost_review_v0.load(V0)
    line_id = next(l.line_id for l in loaded.lines if l.source_id == "INV-1101")
    assert _rule_decision_issues(tmp_path, line_id, "alex@example.test", "R-001") == []


def test_latest_decision_is_deterministic_regardless_of_file_order(tmp_path):
    write_decisions(tmp_path / "a", "2026-10.csv",
        f"2026-10,{CONTRACTOR},alex@example.test,approved,,2026-11-03T02:00:00+00:00,plane,\n")
    write_decisions(tmp_path / "a", "2026-11.csv",
        f"2026-11,{CONTRACTOR},alex@example.test,rejected,,2026-11-03T03:00:00+00:00,plane,\n")
    found, _ = decisions.load_decisions(tmp_path / "a")
    latest = decisions.effective(list(reversed(found)))
    assert latest[("2026-10", CONTRACTOR)].decision == "approved"
    assert latest[("2026-11", CONTRACTOR)].decision == "rejected"


def test_same_instant_in_different_offsets_is_a_contradiction(tmp_path):
    write_decisions(tmp_path, "2026-10.csv",
        "2026-10,el_1,a@x.test,approved,,2026-11-01T09:00:00+08:00,plane,\n"
        "2026-10,el_1,a@x.test,rejected,,2026-11-01T01:00:00+00:00,plane,\n")
    _, errors = decisions.load_decisions(tmp_path)
    assert any("same line, same decided_at" in e for e in errors)


def test_real_decision_files_are_gitignored():
    root = Path(__file__).parents[1]
    import subprocess
    result = subprocess.run(["git", "check-ignore", "-q", "registers/approvals/2026-10.csv"], cwd=root)
    assert result.returncode == 0  # ignored
    result = subprocess.run(["git", "check-ignore", "-q", "registers/approvals/.gitkeep"], cwd=root)
    assert result.returncode == 1  # tracked


def test_pack_shows_the_effective_decision():
    loaded = cost_review_v0.load(V0)
    owner_list, _ = owners.load_owners(REGISTERS / "owners.csv")
    owned, _ = owners.apply_owners(loaded.lines, owner_list, "2026-10")
    rules, _ = approvals.load_rules(REGISTERS / "approval_rules.csv")
    found, _ = decisions.load_decisions(REGISTERS / "approvals")
    pack = approvals.build_pack("2026-10", loaded.lines, owned, rules, "2026-09", decisions.effective(found))
    assert "| approved 2026-11-03 (plane-comment) | el_948c24784f6542d0 |" in pack
    assert "queried" not in pack


# --- revoked and out-of-window rules ---

def test_revoked_rule_is_named_in_the_note():
    loaded = cost_review_v0.load(V0)
    rules, _ = approvals.load_rules(REGISTERS / "approval_rules.csv")
    line = next(l for l in loaded.lines if l.source_id == "INV-1102" and l.line_index == 1)
    result = approvals.evaluate(line, "sam@example.test", rules)
    assert result.rule is None
    assert result.note == "R-002 revoked 2026-10-01"


def test_line_before_revocation_is_still_covered():
    loaded = cost_review_v0.load(V0)
    rules, _ = approvals.load_rules(REGISTERS / "approval_rules.csv")
    line = next(l for l in loaded.lines if l.source_id == "INV-1102" and l.line_index == 1)
    earlier = line.__class__(**{**line.__dict__, "date": date(2026, 9, 30)})
    assert approvals.evaluate(earlier, "sam@example.test", rules).rule.rule_id == "R-002"


def test_expired_rule_is_named_in_the_note():
    loaded = cost_review_v0.load(V0)
    rules, _ = approvals.load_rules(REGISTERS / "approval_rules.csv")
    line = next(l for l in loaded.lines if l.source_id == "INV-1101")
    later = line.__class__(**{**line.__dict__, "date": date(2027, 1, 5)})
    assert approvals.evaluate(later, "alex@example.test", rules).note == "R-001 valid 2026-07-01 to 2026-12-31 only"


# --- periods and baselines ---

@pytest.mark.parametrize("bad", ["2026-1", "2026-13", "2026-00", "2026-10-05", "Oct-2026", ""])
def test_invalid_periods_are_rejected(bad, tmp_path):
    with pytest.raises(ValueError):
        parse_period(bad)
    assert main(["--registers", str(REGISTERS), "run", "--v0", str(V0), "--period", bad, "--out", str(tmp_path / "o")]) == 2
    assert not (tmp_path / "o").exists()


def test_previous_period_wraps_the_year():
    from profit_centres.__main__ import _previous_period
    assert _previous_period("2026-01") == "2025-12"
    assert _previous_period("2026-10") == "2026-09"


def test_coverage_without_a_baseline_states_no_gap():
    text = ledger.coverage_markdown(cost_review_v0.load(V0).lines, "sample.csv")
    assert "Baseline start" not in text
    assert "Treat as incomplete" not in text
    assert "| Geidi IT Services | 5 | 2026-09-03 | 2026-10-20 | AUD 2860.00 |  |" in text


def test_coverage_of_an_empty_source(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_text(V0.read_text(encoding="utf-8").splitlines()[0] + "\n", encoding="utf-8")
    text = ledger.coverage_markdown(cost_review_v0.load(empty).lines, "empty.csv", date(2025, 10, 1))
    assert "Source contained no expense lines" in text


def test_run_without_baseline_succeeds(tmp_path):
    assert main(["--registers", str(REGISTERS), "run", "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path)]) == 0
    assert "Baseline start" not in (tmp_path / "coverage.md").read_text(encoding="utf-8")
