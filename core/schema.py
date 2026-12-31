"""Strict Pydantic v2 canonical schema (100% Decimal arithmetic).

All broker adapters (Morgan Stanley/Solium PDF, Generic Excel template, and
future brokers) MUST emit CanonicalCaseData. The core engine never inspects
broker-specific formats.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Currency(str, Enum):
    USD = "USD"
    CAD = "CAD"
    GBP = "GBP"
    EUR = "EUR"
    SGD = "SGD"


class TxType(str, Enum):
    OPENING_CASH = "OPENING_CASH"
    OPENING_SHARES = "OPENING_SHARES"
    CONTRIBUTION = "CONTRIBUTION"
    BUY = "BUY"
    RSU_VEST = "RSU_VEST"
    DRIP = "DRIP"
    DIVIDEND_GROSS = "DIVIDEND_GROSS"
    WHT = "WHT"
    SALE = "SALE"
    WIRE_OUT = "WIRE_OUT"
    SPLIT = "SPLIT"  # units = split ratio multiplier (e.g. 2.0 for 2-for-1)
    FEE = "FEE"


class PlanBucket(str, Enum):
    ADDITIONAL_EE = "ADDITIONAL_EE"
    BASIC_EE = "BASIC_EE"
    BASIC_ER = "BASIC_ER"
    RSU = "RSU"
    ESPP = "ESPP"
    GENERAL = "GENERAL"


class CaseStatus(str, Enum):
    DRAFT = "DRAFT"
    LOCKED = "LOCKED"


class PracticeType(str, Enum):
    PROPRIETORSHIP = "PROPRIETORSHIP"
    FIRM_LLP = "FIRM_LLP"


class EntityProfile(BaseModel):
    """Separates issuer country, custodian country, and trading/quote currency."""
    model_config = ConfigDict(str_strip_whitespace=True)

    # Table A3 — Issuer
    issuer_name: str
    issuer_country: str = "Canada"
    issuer_address: str = ""
    issuer_zip: str = ""
    issuer_nature: str = "Corporation"
    ticker: str = ""
    isin: str = ""
    exchange: str = "NYSE"
    is_indian_recognized_exchange: bool = False

    # Table A2 — Custodian / Broker
    custodian_name: str
    custodian_country: str = "Canada"
    custodian_address: str = ""
    custodian_zip: str = ""
    account_type: str = "Custodial A/c"
    account_number: str
    ownership: str = "Owner"
    account_open_date: date

    # Trading / statement currency (never inferred from country!)
    quote_currency: Currency = Currency.USD


class CanonicalTransaction(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    tx_id: str
    tx_date: date
    trade_date: Optional[date] = None
    tx_type: TxType
    plan_bucket: PlanBucket = PlanBucket.GENERAL
    # Positive quantity for buys/vests/openings/sales; split ratio for SPLIT
    units: Decimal = Decimal("0")
    unit_price: Decimal = Decimal("0")
    # Signed cash flow in quote_currency (inflow positive, outflow negative)
    cash_amount: Decimal = Decimal("0")
    # Positive Book Value / Cost Basis (for BUY, OPENING_SHARES, RSU_VEST FMV, DRIP)
    # or exact gross proceeds (for SALE)
    book_value: Decimal = Decimal("0")
    # Optional explicit dividend ex-date (for DPS sanity check & lot allocation)
    ex_div_date: Optional[date] = None
    reference: str = ""
    notes: str = ""
    source_page: Optional[int] = None

    @field_validator("units", "unit_price", "cash_amount", "book_value", mode="before")
    @classmethod
    def _to_decimal(cls, v):
        if v is None or v == "":
            return Decimal("0")
        if isinstance(v, Decimal):
            return v
        return Decimal(str(v).replace(",", "").strip())


class StatementControlTotals(BaseModel):
    """Control totals parsed from statement summary / entered on Generic template."""
    statement_start: date
    statement_end: date
    closing_units_by_bucket: dict[str, Decimal] = Field(default_factory=dict)
    closing_bv_by_bucket: dict[str, Decimal] = Field(default_factory=dict)
    closing_cash: Decimal = Decimal("0")
    sold_units_by_bucket: dict[str, Decimal] = Field(default_factory=dict)
    sold_bv_by_bucket: dict[str, Decimal] = Field(default_factory=dict)
    sold_proceeds_total: Optional[Decimal] = None

    @field_validator("closing_cash", "sold_proceeds_total", mode="before")
    @classmethod
    def _to_dec(cls, v):
        if v is None or v == "":
            return None
        return Decimal(str(v).replace(",", "").strip())


class CanonicalCaseData(BaseModel):
    """Output contract of every adapter — input contract of core engine."""
    adapter_name: str
    entity: EntityProfile
    transactions: list[CanonicalTransaction]
    controls: StatementControlTotals
    warnings: list[str] = Field(default_factory=list)


class AuditLogEntry(BaseModel):
    timestamp: datetime
    action: str
    actor: str = ""
    reason: str = ""


class CaseFile(BaseModel):
    """Winman-style isolated per-client-year case.json model."""
    schema_version: str = "1.0"
    client_id: str
    client_label: str
    assessment_year: str  # e.g. "2026-27"
    wp_ref: str = ""
    residential_status: str = "ROR"  # ROR | RNOR | NR
    tax_regime: str = "NEW"
    average_tax_rate_pct: Optional[Decimal] = None  # For Rule 128(5) FTC
    other_foreign_movable_assets_inr: Decimal = Decimal("0")  # For BMA ₹20L check
    form16_er_match_taxed: Optional[bool] = None
    use_prev_weekday_for_rule115_if_sat: bool = False  # Sat 31-May vs Fri 30-May toggle
    use_exact_peak_floor_sale: bool = True  # Ensures Winman Peak >= Sale
    sbi_overrides: dict[str, Decimal] = Field(default_factory=dict)  # e.g. {"USD:2025-06-13": "85.80"}
    reviewer_notes: str = ""  # Optional CA observations printed in Audit PDF Section 6
    status: CaseStatus = CaseStatus.DRAFT
    version: int = 1
    prepared_by: str = ""
    reviewed_by: str = ""
    locked_at: Optional[datetime] = None
    rolled_from_ay: Optional[str] = None
    governing_act: str = "Income-tax Act, 1961"
    source_filename: str = ""
    source_sha256: str = ""
    data: CanonicalCaseData
    audit_log: list[AuditLogEntry] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=datetime.now)


class BrandingSettings(BaseModel):
    """Toggled in Settings page — optional CA proprietorship or firm letterhead."""
    show_ca_branding: bool = False
    practice_type: PracticeType = PracticeType.PROPRIETORSHIP
    auto_wp_ref: bool = True
    wp_prefix: str = "FA"
    firm_name: str = ""
    frn: str = ""
    proprietor_name: str = ""
    partner_names: list[str] = Field(default_factory=list)
    staff_names: list[str] = Field(default_factory=list)
    membership_no: str = ""
    address: str = ""
    logo_filename: str = ""
    show_udin_line: bool = True
    include_legal_sop: bool = True
