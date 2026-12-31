"""FAST-DS Scheme 2026 Valuation Helper (extended deadline: 31-Jan-2027).

Uses the exact same canonical ledger to compute 31-Mar-2026 asset valuation
(FBIL 30-Mar-2026 rate ₹94.6543 / USD per CBDT Supplementary FAQ Q.55),
Category A / B threshold checks (₹1 Cr / ₹5 Cr), and BMA ss. 49/50 ₹20L
movable-asset relief assessment.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from core.fx_market import MarketOHLCStore
from core.ledger import build_fifo_ledger, r2
from core.rules_registry import FASTDS_VALUATION_RATES_DEFAULT, get_rules
from core.schema import CanonicalCaseData


@dataclass(frozen=True)
class FASTDSValuationResult:
    valuation_date: dt.date
    deadline: dt.date
    deadline_note: str
    currency: str
    fx_rate_used: Decimal
    units_on_val_date: Decimal
    cost_bv_ccy: Decimal
    market_price_ccy: Decimal
    market_value_ccy: Decimal
    cash_on_val_date_ccy: Decimal
    total_ccy: Decimal
    total_inr: Decimal
    other_foreign_movable_assets_inr: Decimal
    aggregate_movable_assets_inr: Decimal
    bma_20l_relief_applies: bool
    category_hint: str  # "Cat A <= ₹1 Cr" | "Cat B <= ₹5 Cr" | "Outside FAST-DS"
    note: str


def compute_fastds_2026(
    data: CanonicalCaseData,
    ohlc_store: MarketOHLCStore,
    other_foreign_movable_assets_inr: Decimal = Decimal("0"),
    fx_rate_override: Optional[Decimal] = None,
) -> FASTDSValuationResult:
    rules = get_rules("2026-27")
    val_dt = rules.fastds_valuation_date or dt.date(2026, 3, 31)
    ccy = data.entity.quote_currency.value
    fx_rate = fx_rate_override or FASTDS_VALUATION_RATES_DEFAULT.get(ccy)
    if fx_rate is None:
        raise KeyError(
            f"FAST-DS 2026 FBIL 30-Mar-2026 rate not preloaded for {ccy}; supply fx_rate_override."
        )

    ledger = build_fifo_ledger(data, as_of_date=val_dt)
    units = sum((l.rem_units for l in ledger.open_lots), Decimal("0"))
    cost_bv = sum((l.rem_bv for l in ledger.open_lots), Decimal("0"))
    cash = sum((t.cash_amount for t in data.transactions if t.tx_date <= val_dt), Decimal("0"))
    bar = ohlc_store.get_close_on_or_before(data.entity.ticker.upper(), val_dt)
    mv_ccy = r2(units * bar.close)
    total_ccy = r2(mv_ccy + cash)
    total_inr = r2(total_ccy * fx_rate)
    agg_inr = total_inr + other_foreign_movable_assets_inr

    bma_ok = agg_inr <= rules.bma_movable_relief_limit_inr
    if agg_inr <= rules.fastds_cat_a_limit_inr:
        cat = "Eligible — Category A (<= ₹1 Cr)"
    elif agg_inr <= rules.fastds_cat_b_limit_inr:
        cat = "Eligible — Category B (<= ₹5 Cr)"
    else:
        cat = "Verify Threshold — Exceeds ₹5 Cr"

    return FASTDSValuationResult(
        valuation_date=val_dt,
        deadline=rules.fastds_deadline or dt.date(2027, 1, 31),
        deadline_note=rules.fastds_deadline_note,
        currency=ccy,
        fx_rate_used=fx_rate,
        units_on_val_date=units,
        cost_bv_ccy=cost_bv,
        market_price_ccy=bar.close,
        market_value_ccy=mv_ccy,
        cash_on_val_date_ccy=cash,
        total_ccy=total_ccy,
        total_inr=total_inr,
        other_foreign_movable_assets_inr=other_foreign_movable_assets_inr,
        aggregate_movable_assets_inr=agg_inr,
        bma_20l_relief_applies=bma_ok,
        category_hint=cat,
        note=(
            "FAQ Q.55 FBIL 30-Mar-2026 rate used (31-Mar-2026 holiday). "
            "BMA ₹20L relief protects movable assets ONLY — does NOT excuse undisclosed foreign income (FAQ Q.87: no DTAA/FTC in FAST-DS)."
        ),
    )
