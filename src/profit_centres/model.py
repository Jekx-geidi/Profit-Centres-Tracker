"""Canonical records (ARCHITECTURE_PROPOSAL.md §3.2, DATA_CONTRACT.md).

Records are immutable. Amounts are Decimal, never float. Every record that
comes from a source system carries source_system + source_id.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

CONFIDENCE_LEVELS = ("high", "medium", "low")

DECISIONS = ("approved", "queried", "rejected", "auto-approved-by-rule")

# Only these methods may be reported as a "hard link" (Paul's requirement R5).
HARD_LINK_METHODS = ("direct_id", "procurement_link")
REVENUE_LINK_METHODS = HARD_LINK_METHODS + ("agreement_addition", "manual")


def make_line_id(source_system: str, entity: str, source_id: str, line_index: int) -> str:
    """Stable line ID. Derived from source identity, never from row order."""
    key = "\x1f".join((source_system, entity, source_id, str(line_index)))
    return "el_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class ExpenseLine:
    line_id: str
    source_system: str
    source_id: str
    line_index: int
    entity: str
    supplier: str
    account_code: str
    description: str
    amount: Decimal
    currency: str
    date: date
    tracking: str = ""
    recurring_class: str = ""
    internal_or_passthrough: str = ""
    withholding_tax: Decimal = Decimal("0")

    @property
    def period(self) -> str:
        return self.date.strftime("%Y-%m")


@dataclass(frozen=True)
class SupplierAccount:
    supplier: str
    entity: str
    billing_account_ref: str = ""
    vendor_login_identity: str = ""


@dataclass(frozen=True)
class CentreRef:
    """Pointer only. The centre list lives in Omega / Xero (GEIDIMCP-48)."""

    omega_term_id: str = ""
    xero_tracking_option: str = ""


@dataclass(frozen=True)
class OwnerAssignment:
    subject: str  # supplier name, matched case-insensitively
    entity: str  # blank = all entities
    owner_upn: str
    evidence: str
    confidence: str
    effective_from: date
    effective_to: date | None
    assigned_by: str
    centre_ref: str = ""

    def covers(self, line: ExpenseLine) -> bool:
        if self.subject.casefold() != line.supplier.casefold():
            return False
        if self.entity and self.entity != line.entity:
            return False
        if line.date < self.effective_from:
            return False
        return self.effective_to is None or line.date <= self.effective_to


@dataclass(frozen=True)
class ApprovalRule:
    rule_id: str
    owner_upn: str
    subject: str  # supplier name, or "*" for any supplier the owner owns
    entity: str  # blank = all entities
    max_amount: Decimal
    currency: str
    tolerance_pct: Decimal
    valid_from: date
    valid_to: date
    created_by: str
    revoked_at: date | None = None

    @property
    def ceiling(self) -> Decimal:
        return self.max_amount * (1 + self.tolerance_pct / 100)


@dataclass(frozen=True)
class ApprovalDecision:
    period: str
    line_id: str
    owner_upn: str
    decision: str
    rule_id: str
    decided_at: datetime
    channel: str
    note: str = ""
    source: str = ""  # file:row it was read from


class ReconciliationStatus(StrEnum):
    """As stated by the external reconciliation source. Never inferred here."""

    UNRECONCILED = "unreconciled"
    SUGGESTED = "suggested"
    RECONCILED = "reconciled"
    EXCLUDED = "excluded"


class TransactionType(StrEnum):
    PAYMENT = "payment"
    FEE = "fee"
    REFUND = "refund"
    TRANSFER = "transfer"  # between the group's own accounts
    CONVERSION = "conversion"  # currency exchange leg
    OTHER = "other"


@dataclass(frozen=True)
class DocumentRef:
    """An accounting document the source says a bank line matches."""

    system: str
    document_id: str
    match_method: str
    confidence: str


@dataclass(frozen=True)
class ReconciledTransaction:
    """A bank or card line as an external reconciliation source reports it.

    Original values are kept as given. Profit Centres adds nothing but the
    provenance fields (source_file, source_row, raw_sha256).
    """

    source_system: str
    account_ref: str  # opaque account ID or label; never an account number
    source_id: str
    source_version: str
    entity: str
    date: date
    direction: str  # "in" | "out"; amount is always positive
    amount: Decimal
    currency: str
    transaction_type: TransactionType
    status: ReconciliationStatus
    counterparty_raw: str = ""
    description: str = ""
    parent_source_id: str = ""  # a fee's payment
    business_unit_ref: str = ""
    matched: tuple[DocumentRef, ...] = ()
    evidence: str = ""
    source_file: str = ""
    source_row: int = 0
    raw_sha256: str = ""

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.source_system, self.account_ref, self.source_id)


@dataclass(frozen=True)
class RevenueLink:
    cost_line_id: str
    revenue_source: str
    revenue_source_id: str
    customer_key: str
    method: str
    confidence: str
    evidence: str

    @property
    def is_hard(self) -> bool:
        return self.method in HARD_LINK_METHODS and bool(self.revenue_source_id) and bool(self.evidence)


class ExceptionCategory(StrEnum):
    OWNERSHIP = "ownership"
    BUSINESS_UNIT_MAPPING = "business_unit_mapping"
    BANK_MATCHING = "bank_matching"
    CONFLICTING_RECORDS = "conflicting_records"
    RULES = "rules"
    EVIDENCE = "evidence"
    DECISIONS = "decisions"
    REVENUE_LINK = "revenue_link"
    LEGAL_ENTITY = "legal_entity"
    SOURCE_DATA = "source_data"


@dataclass(frozen=True)
class ExceptionItem:
    subject: str
    reason: str
    information_needed: str
    raised_at: str  # period or run date, kept as text so outputs stay deterministic
    owner: str = ""
    line_ids: tuple[str, ...] = field(default=())
    category: ExceptionCategory = ExceptionCategory.SOURCE_DATA


class CategorisationState(StrEnum):
    """Fiscus's own `status` values (v_transactions, verified at fiscus 5b6edca)."""

    CATEGORISED = "categorised"
    UNCATEGORISED = "uncategorised"  # no Business Unit yet
    UNKNOWN = "unknown"  # parked on purpose as "Unknown"


@dataclass(frozen=True)
class FiscusTransaction:
    """One row of a Fiscus transactions export, as given. No business rule applied.

    Identity is (source_system, balance, wise_reference): Fiscus keys rows by
    (balance_id, wise_reference) and its export carries the balance label, not
    the ID, so a relabelled balance would break identity (WTW_FISCUS_INTEGRATION §4).
    The cardholder name (made_by) is not kept; only whether one was present.
    """

    balance: str
    wise_reference: str
    parent_reference: str
    transaction_type: str  # "payment" | "fee"
    direction: str  # "in" | "out"
    timestamp_utc: datetime
    date: date  # Australia/Sydney calendar date, as Fiscus reports months
    amount: Decimal  # net_amount: never negative, fees are separate rows
    currency: str
    payee: str
    description: str
    business_unit_ref: str
    state: CategorisationState
    note: str
    categorised_by: str
    categorised_at: datetime | None
    made_by_present: bool
    source_file: str
    source_row: int
    raw_sha256: str
    entity: str = ""  # set only from a Finance-confirmed balance → entity register
    source_system: str = "fiscus"

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.source_system, self.balance, self.wise_reference)

    @property
    def period(self) -> str:
        return self.date.strftime("%Y-%m")


MAPPING_STATUSES = ("proposed", "approved", "rejected")


@dataclass(frozen=True)
class BusinessUnitMapping:
    """A source system's Business Unit → a centre reference (GEIDIMCP-48).

    The source keeps its own list (Fiscus is authoritative for its Business
    Units). This register only says how a source name maps to a centre, and
    only `approved` rows are ever applied.
    """

    source_system: str
    source_business_unit: str
    centre_ref: str
    effective_from: date
    effective_to: date | None
    status: str
    evidence: str
    approved_by: str
    source: str = ""  # file:row

    def in_force(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)
