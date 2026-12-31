"""Shared dynamic helpers for Excel & Audit PDF exporters (zero hardcoding)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from core.fx_market import MarketOHLCStore, SBIRateStore
from core.itr3_engine import ITR3Computation
from core.ledger import build_fifo_ledger, r2
from core.schema import CaseFile, TxType


@dataclass(frozen=True)
class PriorYearSnapshot:
    cy_year: int
    as_of_date: dt.date
    ay_label: str
    units_held: Decimal
    bv_ccy: Decimal
    close_price_ccy: Decimal
    securities_ccy: Decimal
    cash_ccy: Decimal
    total_ccy: Decimal
    sbi_rate: Decimal
    total_inr: Decimal
    cy_div_ccy: Decimal


def compute_prior_year_snapshots(
    cf: CaseFile,
    sbi_store: Optional[SBIRateStore],
    ohlc_store: Optional[MarketOHLCStore],
) -> list[PriorYearSnapshot]:
    """Computes 31-Dec prior-year holdings & cash snapshots dynamically."""
    if not sbi_store or not ohlc_store or not cf.data.entity.ticker:
        return []
    if not cf.data.transactions:
        return []

    first_year = min(t.tx_date.year for t in cf.data.transactions)
    curr_cy = int(cf.assessment_year.split("-")[0]) - 1  # e.g. AY 2026-27 -> CY 2025
    if first_year >= curr_cy:
        return []

    ccy = cf.data.entity.quote_currency.value
    ticker = cf.data.entity.ticker.upper()
    out: list[PriorYearSnapshot] = []
    for yr in range(first_year, curr_cy):
        as_of = dt.date(yr, 12, 31)
        try:
            led = build_fifo_ledger(cf.data, as_of_date=as_of)
            bar = ohlc_store.get_close_on_or_before(ticker, as_of)
            sr = sbi_store.get_tt_buy(as_of, ccy=ccy)
        except Exception:
            continue
        units = sum((l.rem_units for l in led.open_lots), Decimal("0"))
        bv = sum((l.rem_bv for l in led.open_lots), Decimal("0"))
        sec_ccy = r2(units * bar.close)
        cash_ccy = sum(
            (t.cash_amount for t in cf.data.transactions if t.tx_date <= as_of),
            Decimal("0"),
        )
        tot_ccy = r2(sec_ccy + cash_ccy)
        div_ccy = sum(
            (
                t.cash_amount
                for t in cf.data.transactions
                if t.tx_type == TxType.DIVIDEND_GROSS
                and dt.date(yr, 1, 1) <= t.tx_date <= as_of
            ),
            Decimal("0"),
        )
        ay_start = yr + 1
        out.append(
            PriorYearSnapshot(
                cy_year=yr,
                as_of_date=as_of,
                ay_label=f"AY {ay_start}–{str(ay_start + 1)[-2:]}",
                units_held=units,
                bv_ccy=bv,
                close_price_ccy=bar.close,
                securities_ccy=sec_ccy,
                cash_ccy=cash_ccy,
                total_ccy=tot_ccy,
                sbi_rate=sr.tt_buy,
                total_inr=r2(tot_ccy * sr.tt_buy),
                cy_div_ccy=div_ccy,
            )
        )
    return out


def fy_quarter_labels(fy_start: dt.date) -> list[str]:
    y = fy_start.year
    return [
        f"Up to 15/06/{y}",
        f"16/06/{y} to 15/09/{y}",
        f"16/09/{y} to 15/12/{y}",
        f"16/12/{y} to 15/03/{y + 1}",
        f"16/03/{y + 1} to 31/03/{y + 1}",
    ]


def compute_quarterly_os(comp: ITR3Computation) -> list[tuple[str, Decimal, Decimal]]:
    buckets = fy_quarter_labels(comp.rules.fy_start)
    totals = {b: [Decimal("0"), Decimal("0")] for b in buckets}
    for d in comp.dividends_all:
        if d.in_fy_os and d.os_bucket in totals:
            totals[d.os_bucket][0] += d.gross_r115_inr
            totals[d.os_bucket][1] += d.wht_r115_inr
    return [(b, totals[b][0], totals[b][1]) for b in buckets]


def sbi_page_short(label: str) -> str:
    if "Page 2" in label:
        return "P2"
    if "Page 1" in label:
        return "P1"
    if "Override" in label:
        return "OVR"
    return "—"
