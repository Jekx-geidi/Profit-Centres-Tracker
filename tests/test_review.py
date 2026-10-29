"""Monthly review page. Synthetic fixtures only; no live calls."""

from __future__ import annotations

import csv
import re
import shutil
from pathlib import Path

import pytest

from profit_centres import review
from profit_centres.__main__ import main
from profit_centres.pipeline import build

FIXTURES = Path(__file__).parent / "fixtures"
REGISTERS = FIXTURES / "registers"
V0 = FIXTURES / "cost_review_v0_sample.csv"
SAMPLE = FIXTURES / "reconciliation_sample.csv"
UPDATE = FIXTURES / "reconciliation_update.csv"


def generate(out: Path, *extra: str, v0: Path = V0, registers: Path = REGISTERS) -> int:
    return main(["--registers", str(registers), "review", "--v0", str(v0), "--period", "2026-10", "--out", str(out), *extra])


def page(out: Path) -> str:
    return (out / "reviews" / "2026-10" / "index.html").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def full(tmp_path_factory) -> str:
    out = tmp_path_factory.mktemp("review")
    assert generate(out, "--reconciliation", str(SAMPLE), "--reconciliation", str(UPDATE), "--baseline-start", "2025-10-01") == 0
    return page(out)


def test_page_is_written_where_documented(tmp_path):
    assert generate(tmp_path) == 0
    assert (tmp_path / "reviews" / "2026-10" / "index.html").is_file()
    assert (tmp_path / "reviews" / "2026-10" / "review_manifest.json").is_file()


def test_page_is_read_only_and_self_contained(full):
    assert "Read-only report." in full
    for forbidden in ("<form", "<button", "<script", "<input", "<iframe", "<img", "<link", "http://", "https://", "@import", "url("):
        assert forbidden not in full.lower(), forbidden


def test_amounts_stay_in_their_own_currency(full):
    overview = full.split('id="overview"')[1].split('id="owners"')[0]
    assert '<span class="cur">AUD</span> 1,660.00' in overview   # Oct lines: 1250 + 400 + 40 - 30
    assert '<span class="cur">PHP</span> 10,099.00' in overview  # 10000 + 99
    assert "11,759" not in full                                   # never AUD + PHP


def test_bank_lines_are_never_added_to_accounting_expense(full, tmp_path):
    assert generate(tmp_path) == 0
    without_bank = page(tmp_path)
    accounting = lambda html: html.split("Accounting expense lines</h3>")[1].split("</div><div class=\"card\">")[0]
    assert accounting(full) == accounting(without_bank)


def test_conflicts_are_shown_but_not_totalled(full):
    assert "Conflict: not totalled" in full
    assert "Unresolved conflicts: <strong>1</strong> (amounts not totalled)" in full
    assert "105.00" not in full and "113.00" not in full


def test_approval_states(full):
    assert ">Approved</span>" in full                 # Demo Contractor, recorded decision
    assert ">Covered by rule R-001</span>" in full     # Example Cloud within tolerance
    assert ">Awaiting decision</span>" in full         # Sample Licences 40.00, no decision, rule revoked
    assert ">No owner</span>" in full                  # Unowned Supplier
    assert "standing rule not applied: R-002 revoked 2026-10-01" in full
    assert ">Superseded</span>" in full and ">In effect</span>" in full   # decision history kept
    assert "Revoked 2026-10-01" in full


def test_every_exception_is_on_the_page(full, tmp_path):
    assert main(["--registers", str(REGISTERS), "run", "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path),
                 "--reconciliation", str(SAMPLE), "--reconciliation", str(UPDATE), "--baseline-start", "2025-10-01"]) == 0
    with (tmp_path / "exception_queue.csv").open(encoding="utf-8") as fh:
        queued = len(list(csv.DictReader(fh)))
    assert f'Exceptions ({queued})</h2>' in full
    for _, title in review.CATEGORY_TITLES:
        assert f"<h3>{title} <span" in full, title


def test_missing_data_is_not_shown_as_zero(tmp_path):
    assert generate(tmp_path) == 0
    html = page(tmp_path)
    assert "Not available: no bank import was supplied for this run." in html
    assert "No baseline start date was given" in html
    assert "No approved Business Unit mappings" not in html  # the fixture register has approved rows
    assert ">Unallocated</span>" in html
    assert "None found." in html


def test_production_registers_report_missing_mappings(tmp_path):
    registers = tmp_path / "registers"
    shutil.copytree(REGISTERS, registers)
    (registers / "business_unit_mappings.csv").write_text(
        (Path(__file__).parents[1] / "registers" / "business_unit_mappings.csv").read_text(encoding="utf-8"), encoding="utf-8")
    assert generate(tmp_path / "out", registers=registers) == 0
    assert "No approved Business Unit mappings" in page(tmp_path / "out")


def test_dynamic_content_is_escaped(tmp_path):
    hostile = tmp_path / "v0.csv"
    rows = V0.read_text(encoding="utf-8").splitlines()
    rows.append('Geidi IT Services,INV-<b>,1,2026-10-22,"<script>alert(""x"")</script>",6-999,"<img src=x onerror=alert(1)> & \'q\'",5.00,AUD,,,')
    hostile.write_text("\n".join(rows) + "\n", encoding="utf-8")
    assert generate(tmp_path / "out", v0=hostile) == 0
    html = page(tmp_path / "out")
    assert "<script" not in html.lower() and "<img" not in html.lower() and "<b>" not in html
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt; &amp; &#x27;q&#x27;" in html


ARGS = ("--reconciliation", str(SAMPLE), "--reconciliation", str(UPDATE), "--baseline-start", "2025-10-01")


def test_two_identical_runs_give_byte_identical_pages(tmp_path):
    assert generate(tmp_path / "a", *ARGS) == 0
    assert generate(tmp_path / "b", *ARGS) == 0
    assert (tmp_path / "a/reviews/2026-10/index.html").read_bytes() == (tmp_path / "b/reviews/2026-10/index.html").read_bytes()


def test_a_repeated_import_changes_only_the_inputs_list(tmp_path):
    assert generate(tmp_path / "a", *ARGS) == 0
    assert generate(tmp_path / "b", *ARGS, "--reconciliation", str(SAMPLE)) == 0
    a, b = page(tmp_path / "a"), page(tmp_path / "b")
    assert a.split("<footer")[0] == b.split("<footer")[0]  # every figure, line and exception identical
    assert "reconciliation_3" in b and "reconciliation_3" not in a  # the extra file is still recorded


def test_render_is_pure_and_carries_no_run_timestamp():
    p = build(V0, REGISTERS, "2026-10")
    html = review.render(p)
    assert html == review.render(p)
    # The only times on the page are recorded decision times, which come from the register.
    times = set(re.findall(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}", html))
    assert times == {d.decided_at.isoformat() for d in p.decisions}


@pytest.mark.parametrize("period", ["2026-13", "2026-1", "October"])
def test_invalid_period_writes_nothing(tmp_path, period):
    code = main(["--registers", str(REGISTERS), "review", "--v0", str(V0), "--period", period, "--out", str(tmp_path / "o")])
    assert code == 2
    assert not (tmp_path / "o").exists()


def test_register_errors_write_nothing(tmp_path):
    registers = tmp_path / "registers"
    shutil.copytree(REGISTERS, registers)
    with (registers / "owners.csv").open("a", encoding="utf-8") as fh:
        fh.write("Bad,,nope,,ev,high,2026-01-01,,x\n")
    assert generate(tmp_path / "o", registers=registers) == 1
    assert not (tmp_path / "o").exists()


def test_missing_input_file_is_an_error_not_a_crash(tmp_path, capsys):
    assert generate(tmp_path / "o", v0=tmp_path / "nope.csv") == 2
    err = capsys.readouterr().err
    assert "not found:" in err and "nope.csv" in err
    assert not (tmp_path / "o").exists()


def test_missing_reconciliation_file_is_an_error(tmp_path):
    assert generate(tmp_path / "o", "--reconciliation", str(tmp_path / "missing.csv")) == 2
    assert not (tmp_path / "o").exists()
