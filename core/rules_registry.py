"""AY-versioned Indian statutory tax rules & deadlines registry.

Separating rules by Assessment Year guarantees that future Income-tax Act, 2025
updates (AY 2027-28+) never alter frozen AY 2026-27 (Income-tax Act, 1961) logic.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class AYTaxRules:
    assessment_year: str
    fy_start: date
    fy_end: date
    cy_start: date
    cy_end: date
    governing_act: str
    rules_citation: str
    # Foreign shares holding threshold (months; NOT Indian-exchange listed)
    foreign_share_ltcg_months: int
    foreign_share_ltcg_rate: Decimal
    ltcg_indexation_allowed: bool
    ltcg_112a_exempt_applies: bool
    stcg_111a_applies: bool
    # Statutory citations
    cite_global_income: str
    cite_cg_charge: str
    cite_stca_def: str
    cite_ltca_def: str
    cite_ltcg_rate: str
    cite_dividends: str
    cite_schedule_fa: str
    cite_fx_income: str
    cite_ftc: str
    cite_bma_penalty: str
    cite_bma_20l_relief: str
    # Filing deadlines
    belated_deadline: date
    revised_deadline: date
    fee_free_revision_end: date
    revision_fee_low: Decimal
    revision_fee_std: Decimal
    # BMA & FAST-DS constants
    bma_movable_relief_limit_inr: Decimal
    fastds_valuation_date: Optional[date] = None
    fastds_deadline: Optional[date] = None
    fastds_deadline_note: str = ""
    fastds_cat_a_limit_inr: Decimal = Decimal("10000000")  # ₹1 Cr
    fastds_cat_b_limit_inr: Decimal = Decimal("50000000")  # ₹5 Cr


from typing import Optional  # noqa: E402

RULES_REGISTRY: dict[str, AYTaxRules] = {
    "2026-27": AYTaxRules(
        assessment_year="2026-27",
        fy_start=date(2025, 4, 1),
        fy_end=date(2026, 3, 31),
        cy_start=date(2025, 1, 1),
        cy_end=date(2025, 12, 31),
        governing_act="Income-tax Act, 1961",
        rules_citation="Income-tax Rules, 1962",
        foreign_share_ltcg_months=24,
        foreign_share_ltcg_rate=Decimal("0.125"),
        ltcg_indexation_allowed=False,
        ltcg_112a_exempt_applies=False,
        stcg_111a_applies=False,
        cite_global_income="Section 5(1), Income-tax Act, 1961",
        cite_cg_charge="Sections 45(1) & 48, Income-tax Act, 1961",
        cite_stca_def="Section 2(42A) (as amended by Finance (No. 2) Act, 2024 w.e.f. 23-Jul-2024)",
        cite_ltca_def="Section 2(29AA), Income-tax Act, 1961",
        cite_ltcg_rate="Section 112(1)(a) (12.5% without indexation)",
        cite_dividends="Sections 56(2) & 57, Income-tax Act, 1961",
        cite_schedule_fa="4th Proviso to Section 139(1), Income-tax Act, 1961",
        cite_fx_income="Rule 115, Income-tax Rules, 1962",
        cite_ftc="Rule 128(5) & (9), Form 67, Section 90 DTAA",
        cite_bma_penalty="Sections 43 & 50, BMA 2015",
        cite_bma_20l_relief="BMA ss. 49/50 (₹20L movable-asset relief, retrospective w.e.f. 01-Oct-2024, FA 2026)",
        belated_deadline=date(2026, 12, 31),
        revised_deadline=date(2027, 3, 31),
        fee_free_revision_end=date(2026, 12, 31),
        revision_fee_low=Decimal("1000"),
        revision_fee_std=Decimal("5000"),
        bma_movable_relief_limit_inr=Decimal("2000000"),
        fastds_valuation_date=date(2026, 3, 31),
        fastds_deadline=date(2027, 1, 31),
        fastds_deadline_note=(
            "Extended from 31-Dec-2026 to 31-Jan-2027 per @IncomeTaxIndia announcement "
            "(30-Dec-2026); confirm formal CBDT gazette notification amending Notif. 114/2026."
        ),
    ),
    "2027-28": AYTaxRules(
        assessment_year="2027-28",
        fy_start=date(2026, 4, 1),
        fy_end=date(2027, 3, 31),
        cy_start=date(2026, 1, 1),
        cy_end=date(2026, 12, 31),
        governing_act="Income-tax Act, 2025 (verify final notified section mapping)",
        rules_citation="Income-tax Rules, 2026 (verify final notified rule mapping)",
        foreign_share_ltcg_months=24,
        foreign_share_ltcg_rate=Decimal("0.125"),
        ltcg_indexation_allowed=False,
        ltcg_112a_exempt_applies=False,
        stcg_111a_applies=False,
        cite_global_income="Income-tax Act, 2025 — equivalent to s. 5(1) [verify section #]",
        cite_cg_charge="Income-tax Act, 2025 — equivalent to ss. 45/48 [verify section #]",
        cite_stca_def="Income-tax Act, 2025 — 24-month foreign-share rule [verify section #]",
        cite_ltca_def="Income-tax Act, 2025 — LTCA definition [verify section #]",
        cite_ltcg_rate="Income-tax Act, 2025 — 12.5% without indexation [verify section #]",
        cite_dividends="Income-tax Act, 2025 — Income from Other Sources [verify section #]",
        cite_schedule_fa="Income-tax Act, 2025 — Mandatory ROR FA disclosure [verify section #]",
        cite_fx_income="Preceding month-end SBI TTBR [verify Income-tax Rules, 2026 #]",
        cite_ftc="FTC Rule & Form [verify Income-tax Rules, 2026 #]",
        cite_bma_penalty="Sections 43 & 50, BMA 2015",
        cite_bma_20l_relief="BMA ss. 49/50 (₹20L movable-asset relief)",
        belated_deadline=date(2027, 12, 31),
        revised_deadline=date(2028, 3, 31),
        fee_free_revision_end=date(2027, 12, 31),
        revision_fee_low=Decimal("1000"),
        revision_fee_std=Decimal("5000"),
        bma_movable_relief_limit_inr=Decimal("2000000"),
    ),
}

# FAST-DS 2026 FAQ Q.55 FBIL reference rates for 30-Mar-2026 (31-Mar-2026 bank holiday!)
FASTDS_VALUATION_RATES_DEFAULT: dict[str, Decimal] = {
    "USD": Decimal("94.6543"),  # Confirmed verbatim in CBDT Supplementary FAQ Q.55!
}


def get_rules(assessment_year: str) -> AYTaxRules:
    if assessment_year not in RULES_REGISTRY:
        raise KeyError(
            f"Unsupported Assessment Year '{assessment_year}'. "
            f"Configured: {sorted(RULES_REGISTRY.keys())}"
        )
    return RULES_REGISTRY[assessment_year]


def add_calendar_months(d: date, months: int) -> date:
    """Exact calendar month addition (leap-year aware)."""
    import calendar
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(d.day, last_day))


def is_long_term_foreign_share(acq_date: date, transfer_date: date, months: int = 24) -> bool:
    """Strict Indian law test: LTCA ONLY if held for MORE than `months` calendar months.

    Example (leap year 2024):
      15-Jun-2023 + 24 months = 15-Jun-2025 -> transfer on 13-Jun-2025 (729 days) is STCG!
      15-May-2023 + 24 months = 15-May-2025 -> transfer on 13-Jun-2025 (760 days) is LTCG!
    Avoids Winman's `729 / 30 = 24.3` rounding bug.
    """
    cutoff = add_calendar_months(acq_date, months)
    return transfer_date > cutoff


def prev_month_end(d: date) -> date:
    """Rule 115 specified date: last day of the calendar month preceding `d`."""
    from datetime import timedelta
    return d.replace(day=1) - timedelta(days=1)


def advance_tax_bucket(d: date, fy_start: date) -> str:
    """Returns exact ITR-3 Schedule OS Point 10(i) / Schedule CG Section F bucket."""
    y = fy_start.year
    if d <= date(y, 6, 15):
        return f"Up to 15/06/{y}"
    if d <= date(y, 9, 15):
        return f"16/06/{y} to 15/09/{y}"
    if d <= date(y, 12, 15):
        return f"16/09/{y} to 15/12/{y}"
    if d <= date(y + 1, 3, 15):
        return f"16/12/{y} to 15/03/{y + 1}"
    return f"16/03/{y + 1} to 31/03/{y + 1}"
