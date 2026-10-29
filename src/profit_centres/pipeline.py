"""One monthly pipeline run, in memory. Shared by `run` (files) and `review` (HTML page).

Reads local files only. Raises PipelineError, before anything is written, if
any input or register fails validation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from profit_centres import approvals, card_spend, classify, decisions, mappings, owners, revenue
from profit_centres._io import parse_period
from profit_centres.model import (
    ApprovalDecision, ApprovalRule, BusinessUnitMapping, ExceptionItem, ExpenseLine, OwnerAssignment, RevenueLink,
)
from profit_centres.sources import cost_review_v0, fiscus
from profit_centres.sources.reconciliation import CsvReconciliationSource


class PipelineError(Exception):
    def __init__(self, what: str, errors: list[str], code: int = 1):
        super().__init__(f"{len(errors)} {what} error(s)")
        self.what = what
        self.errors = errors
        self.code = code


@dataclass
class Pipeline:
    period: str
    previous_period: str
    baseline_start: date | None
    lines: list[ExpenseLine]
    owned: dict[str, OwnerAssignment]
    rules: list[ApprovalRule]
    links: list[RevenueLink]
    decisions: list[ApprovalDecision]
    effective_decisions: dict[tuple[str, str], ApprovalDecision]
    mappings: list[BusinessUnitMapping]
    source_categories: dict[str, set[str]] | None
    merged: classify.MergeResult
    classified: list[classify.Classified]
    resolutions: dict[str, mappings.Resolution]
    bank_imported: bool
    inputs: dict[str, Path]
    card: card_spend.CardSpend | None = None  # WTW/Fiscus card spend, when an export is supplied
    exceptions: list[ExceptionItem] = field(default_factory=list)


def previous_period(period: str) -> str:
    year, month = map(int, period.split("-"))
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def validate_registers(registers: Path, known_line_ids: set[str] | None = None,
                       source_categories: dict[str, set[str]] | None = None):
    owner_list, errors = owners.load_owners(registers / "owners.csv")
    rules, rule_errors = approvals.load_rules(registers / "approval_rules.csv")
    links, link_errors = revenue.load_links(registers / "revenue_links.csv", known_line_ids)
    decision_list, decision_errors = decisions.load_decisions(registers / "approvals", {r.rule_id for r in rules})
    mapping_list, mapping_errors = mappings.load_mappings(registers / "business_unit_mappings.csv", source_categories)
    balance_entities, entity_errors = card_spend.load_balance_entities(registers / "fiscus_balance_entities.csv")
    return (owner_list, rules, links, decision_list, mapping_list, balance_entities,
            errors + rule_errors + link_errors + decision_errors + mapping_errors + entity_errors)


def build(
    v0: Path,
    registers: Path,
    period: str,
    reconciliation: list[Path] = (),
    baseline_start: date | None = None,
    revenue_scope: set[str] = frozenset(),
    source_categories_path: Path | None = None,
    fiscus_exports: list[Path] = (),
) -> Pipeline:
    try:
        parse_period(period)
    except ValueError as exc:
        raise PipelineError("--period", [str(exc)], code=2) from exc

    source_categories = None
    if source_categories_path is not None:
        source_categories, errors = mappings.load_source_categories(source_categories_path)
        if errors:
            raise PipelineError("source category snapshot", errors)

    loaded = cost_review_v0.load(v0)
    owner_list, rules, links, decision_list, mapping_list, balance_entities, errors = validate_registers(
        registers, {l.line_id for l in loaded.lines}, source_categories)
    if errors:
        raise PipelineError("register", errors)

    bank, errors = [], []
    for path in reconciliation:
        fetched = CsvReconciliationSource(path).fetch()
        errors += fetched.errors
        bank += fetched.transactions
    if errors:
        raise PipelineError("reconciliation import", errors)

    card_rows, errors = [], []
    for path in fiscus_exports:
        exported = fiscus.load_export(path)
        errors += exported.errors
        card_rows += exported.transactions
    if errors:
        raise PipelineError("Fiscus export", errors)
    card = card_spend.build(card_rows, balance_entities, mapping_list, source_categories, period) if fiscus_exports else None

    owned, owner_exceptions = owners.apply_owners(loaded.lines, owner_list, period)
    decision_errors, decision_exceptions = decisions.check_against_ledger(decision_list, loaded.lines, owned, rules)
    if decision_errors:
        raise PipelineError("approval decision", decision_errors)

    merged = classify.merge(bank)
    classified = classify.classify(merged, loaded.lines)
    resolutions = mappings.resolve_bank_lines(classified, mapping_list, source_categories)

    inputs = {
        "cost_review_v0": v0,
        "owners": registers / "owners.csv",
        "approval_rules": registers / "approval_rules.csv",
        "revenue_links": registers / "revenue_links.csv",
        "business_unit_mappings": registers / "business_unit_mappings.csv",
    }
    inputs.update({f"approval_decisions_{p.stem}": p for p in sorted((registers / "approvals").glob("*.csv"))})
    inputs.update({f"reconciliation_{i + 1}": p for i, p in enumerate(reconciliation)})
    inputs.update({f"fiscus_{i + 1}": p for i, p in enumerate(fiscus_exports)})
    if (registers / "fiscus_balance_entities.csv").exists():
        inputs["fiscus_balance_entities"] = registers / "fiscus_balance_entities.csv"
    if source_categories_path is not None:
        inputs["source_categories"] = source_categories_path

    return Pipeline(
        period=period, previous_period=previous_period(period), baseline_start=baseline_start,
        lines=loaded.lines, owned=owned, rules=rules, links=links, decisions=decision_list,
        effective_decisions=decisions.effective(decision_list), mappings=mapping_list,
        source_categories=source_categories, merged=merged, classified=classified, resolutions=resolutions,
        bank_imported=bool(reconciliation), inputs=inputs, card=card,
        exceptions=(
            loaded.exceptions + owner_exceptions + decision_exceptions
            + revenue.unlinked(loaded.lines, links, set(revenue_scope), period)
            + classify.exceptions(classified, period)
            + mappings.exceptions(classified, resolutions, period)
            + (card.exceptions if card else [])
        ),
    )
