"""Annual ITR-3 Calculation Engine (Schedule FA A2/A3, CG, OS, FSI/TR/Form 67).

Strictly separates:
- Schedule FA (Calendar Year: 01-Jan to 31-Dec, exact-date SBI TTBR)
- Income Schedules CG/OS/FSI (Financial Year: 01-Apr to 31-Mar, Rule 115)
Zero float math — 100% Decimal precision until display/export!
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from core.fx_market import MarketOHLCStore, SBIRateResult, SBIRateStore
from core.ledger import build_fifo_ledger, r0, r2
from core.rules_registry import (
    AYTaxRules,
    advance_tax_bucket,
    get_rules,
    is_long_term_foreign_share,
    prev_month_end,
)
from core.schema import CanonicalCaseData, PlanBucket, TxType


@dataclass
class TableA3LotRow:
    lot_id: str
    acq_date: dt.date
    status: str  # "SOLD" | "HELD"
    plan_bucket: str
    units: Decimal
    unit_price_ccy: Decimal
    cost_bv_ccy: Decimal
    sbi_acq_date: dt.date
    sbi_acq_rate: Decimal
    init_inr: Decimal
    peak_date: dt.date
    peak_high_ccy: Decimal
    peak_sbi_rate: Decimal
    peak_inr: Decimal
    closing_ccy: Decimal
    closing_inr: Decimal
    div_ccy: Decimal
    div_inr: Decimal
    sale_ccy: Decimal
    sale_inr: Decimal
    note: str = ""


@dataclass
class TableA3GroupedRow:
    acq_date: dt.date
    status: str
    plans: list[str]
    units: Decimal
    init_inr: Decimal
    peak_inr: Decimal
    peak_inr_winman: Decimal  # Optional floor at sale_inr when settlement FX > peak-date FX
    closing_inr: Decimal
    div_inr: Decimal
    sale_inr: Decimal
    peak_date: dt.date


@dataclass
class TableA2CashEvent:
    tx_date: dt.date
    description: str
    cash_flow_ccy: Decimal
    running_ccy: Decimal
    sbi_rate: Decimal
    running_inr: Decimal
    flow_type: str


@dataclass
class TableA2Summary:
    opening_cash_ccy: Decimal
    opening_cash_inr: Decimal
    closing_cash_ccy: Decimal
    closing_cash_inr: Decimal
    peak_cash_incl_wire_date: dt.date
    peak_cash_incl_wire_ccy: Decimal
    peak_cash_incl_wire_inr: Decimal
    peak_cash_excl_wire_date: dt.date
    peak_cash_excl_wire_ccy: Decimal
    peak_cash_excl_wire_inr: Decimal
    cy_gross_div_ccy: Decimal
    cy_gross_div_inr: Decimal
    cy_sale_proceeds_ccy: Decimal
    cy_sale_proceeds_inr: Decimal
    events: list[TableA2CashEvent] = field(default_factory=list)


@dataclass
class CGLotRow:
    lot_id: str
    acq_date: dt.date
    sale_date: dt.date
    plan_bucket: str
    holding_days: int
    classification: str  # "LTCG" | "STCG"
    units: Decimal
    cost_bv_ccy: Decimal
    r115_acq_date: dt.date
    r115_acq_rate: Decimal
    cost_inr: Decimal
    sale_ccy: Decimal
    r115_sale_date: dt.date
    r115_sale_rate: Decimal
    sale_inr: Decimal
    gain_inr: Decimal
    bucket: str


@dataclass
class DividendRow:
    pay_date: dt.date
    ex_div_date: Optional[dt.date]
    gross_by_bucket: dict[str, Decimal]
    gross_ccy: Decimal
    wht_ccy: Decimal
    net_ccy: Decimal
    exact_sbi_rate: Decimal
    gross_fa_inr: Decimal
    wht_fa_inr: Decimal
    r115_date: dt.date
    r115_rate: Decimal
    gross_r115_inr: Decimal
    wht_r115_inr: Decimal
    os_bucket: str
    in_cy_fa: bool
    in_fy_os: bool


@dataclass
class ITR3Computation:
    assessment_year: str
    rules: AYTaxRules
    a3_lots: list[TableA3LotRow]
    a3_grouped: list[TableA3GroupedRow]
    a2: TableA2Summary
    cg_lots: list[CGLotRow]
    dividends_all: list[DividendRow]
    # Exact headline totals
    sold_units: Decimal
    held_units: Decimal
    sold_bv_ccy: Decimal
    held_bv_ccy: Decimal
    a3_init_inr: Decimal
    a3_peak_inr: Decimal
    a3_close_inr: Decimal
    a3_div_inr: Decimal
    a3_sale_inr: Decimal
    ltcg_lots_count: int
    stcg_lots_count: int
    ltcg_fvc_inr: Decimal
    ltcg_cost_inr: Decimal
    ltcg_gain_inr: Decimal
    stcg_fvc_inr: Decimal
    stcg_cost_inr: Decimal
    stcg_gain_inr: Decimal
    fy_os_gross_ccy: Decimal
    fy_os_gross_inr: Decimal
    fy_os_wht_ccy: Decimal
    fy_os_wht_inr: Decimal
    ftc_tax_payable_india_inr: Optional[Decimal]
    ftc_relief_inr: Optional[Decimal]
    sbi_used: dict[str, SBIRateResult]
    warnings: list[str] = field(default_factory=list)


def _infer_ex_div_date(pay_date: dt.date, explicit: Optional[dt.date]) -> dt.date:
    """If ex-div date is absent, use standard corporate-action fallback (~30 days prior).

    Note: for CGI Inc. statements we also accept known exact ex-div lookup map
    or user-supplied ex_div_date in Generic Excel template.
    """
    if explicit is not None:
        return explicit
    return pay_date - dt.timedelta(days=34)


def compute_itr3(
    data: CanonicalCaseData,
    assessment_year: str,
    sbi_store: SBIRateStore,
    ohlc_store: MarketOHLCStore,
    average_tax_rate_pct: Optional[Decimal] = None,
    use_prev_weekday_for_rule115_if_sat: bool = False,
    floor_peak_at_sale: bool = True,
    known_ex_div_dates: Optional[dict[dt.date, dt.date]] = None,
) -> ITR3Computation:
    """Executes full AY ITR-3 Schedule FA + CG + OS + FSI/TR computation."""
    rules = get_rules(assessment_year)
    ccy = data.entity.quote_currency.value
    ticker = data.entity.ticker.upper()
    sbi_used: dict[str, SBIRateResult] = {}
    warnings: list[str] = list(data.warnings)

    def fetch_sbi(d: dt.date, force_prev_wd: bool = False) -> SBIRateResult:
        key = f"{ccy}:{d.isoformat()}{':PWD' if force_prev_wd else ''}"
        if key not in sbi_used:
            sbi_used[key] = sbi_store.get_tt_buy(
                d, ccy=ccy, force_prev_weekday=force_prev_wd
            )
        return sbi_used[key]

    # Build FIFO ledger as of CY end (31-Dec-2025 for AY 2026-27)
    cy_ledger = build_fifo_ledger(data, as_of_date=rules.cy_end)
    warnings.extend(cy_ledger.split_warnings)

    # Filter sales belonging to CY (for Table A3) vs FY (for Schedule CG)
    cy_sold = [s for s in cy_ledger.sold_matches if rules.cy_start <= s.sale_date <= rules.cy_end]
    cy_open = cy_ledger.open_lots

    # Check purchase fills vs OHLC daily range (sanity flag, deduped by date+price!)
    seen_fill_warns: set[tuple[dt.date, Decimal]] = set()
    for t in data.transactions:
        if t.tx_type in (TxType.BUY, TxType.DRIP) and rules.cy_start <= t.tx_date <= rules.cy_end:
            key_fp = (t.tx_date, t.unit_price)
            if key_fp in seen_fill_warns:
                continue
            bar = ohlc_store.get_bar(ticker, t.tx_date)
            if bar and not (bar.low - Decimal("0.10") <= t.unit_price <= bar.high + Decimal("0.10")):
                seen_fill_warns.add(key_fp)
                warnings.append(
                    f"Fill price {t.unit_price} on {t.tx_date} outside OHLC [{bar.low}, {bar.high}] "
                    "(verify execution vs. posting date)."
                )

    # Build historical dividend events (all payouts in statement)
    div_by_date: dict[dt.date, dict[str, Decimal]] = defaultdict(dict)
    wht_by_date: dict[dt.date, Decimal] = defaultdict(lambda: Decimal("0"))
    ex_override: dict[dt.date, Optional[dt.date]] = {}
    for t in data.transactions:
        if t.tx_type == TxType.DIVIDEND_GROSS:
            bk = t.plan_bucket.value
            div_by_date[t.tx_date][bk] = div_by_date[t.tx_date].get(bk, Decimal("0")) + t.cash_amount
            if t.ex_div_date:
                ex_override[t.tx_date] = t.ex_div_date
        elif t.tx_type == TxType.WHT:
            wht_by_date[t.tx_date] += abs(t.cash_amount)

    known_ex = known_ex_div_dates or {}
    dividends_all: list[DividendRow] = []
    for pay_dt in sorted(div_by_date.keys()):
        g_bkts = div_by_date[pay_dt]
        g_tot = sum(g_bkts.values(), Decimal("0"))
        w_tot = wht_by_date.get(pay_dt, Decimal("0"))
        ex_dt = ex_override.get(pay_dt) or known_ex.get(pay_dt)
        sbi_ex = fetch_sbi(pay_dt)
        r115_dt = prev_month_end(pay_dt)
        sbi_r115 = fetch_sbi(r115_dt, force_prev_wd=use_prev_weekday_for_rule115_if_sat)
        in_cy = rules.cy_start <= pay_dt <= rules.cy_end
        in_fy = rules.fy_start <= pay_dt <= rules.fy_end
        dividends_all.append(
            DividendRow(
                pay_date=pay_dt,
                ex_div_date=ex_dt,
                gross_by_bucket=dict(g_bkts),
                gross_ccy=g_tot,
                wht_ccy=w_tot,
                net_ccy=g_tot - w_tot,
                exact_sbi_rate=sbi_ex.tt_buy,
                gross_fa_inr=r2(g_tot * sbi_ex.tt_buy),
                wht_fa_inr=r2(w_tot * sbi_ex.tt_buy),
                r115_date=r115_dt,
                r115_rate=sbi_r115.tt_buy,
                gross_r115_inr=r2(g_tot * sbi_r115.tt_buy),
                wht_r115_inr=r2(w_tot * sbi_r115.tt_buy),
                os_bucket=advance_tax_bucket(pay_dt, rules.fy_start) if in_fy else "",
                in_cy_fa=in_cy,
                in_fy_os=in_fy,
            )
        )

    # Allocate CY 2025 gross dividends pro-rata by EXACT PlanBucket across lots held prior to ex-div
    # Combine open & sold references for allocation
    for dv in dividends_all:
        if not dv.in_cy_fa:
            continue
        cutoff = _infer_ex_div_date(dv.pay_date, dv.ex_div_date)
        for bk_str, gross_amt in dv.gross_by_bucket.items():
            elig_sold = [
                s for s in cy_sold if s.plan_bucket.value == bk_str and s.acq_date < cutoff
            ]
            elig_open = [
                o for o in cy_open if o.plan_bucket.value == bk_str and o.acq_date < cutoff
            ]
            tot_u = sum((x.units for x in elig_sold), Decimal("0")) + sum(
                (x.rem_units for x in elig_open), Decimal("0")
            )
            if tot_u <= 0:
                warnings.append(
                    f"Dividend on {dv.pay_date} ({bk_str} {gross_amt}) found 0 eligible units before {cutoff}."
                )
                continue
            # Allocate pro-rata with exact last-lot rounding plug so sum(lot.div_inr) == exact bucket INR
            elig_all: list[tuple[str, object, Decimal]] = [
                ("S", x, x.units) for x in elig_sold
            ] + [("O", x, x.rem_units) for x in elig_open]
            bkt_inr_target = r2(gross_amt * dv.exact_sbi_rate)
            allocated_ccy = Decimal("0")
            allocated_inr = Decimal("0")
            for idx, (_kind, obj, qty) in enumerate(elig_all):
                if idx == len(elig_all) - 1:
                    lot_ccy = gross_amt - allocated_ccy
                    lot_inr = bkt_inr_target - allocated_inr
                else:
                    share = qty / tot_u
                    lot_ccy = (gross_amt * share).quantize(Decimal("0.000001"))
                    lot_inr = r2(bkt_inr_target * share)
                    allocated_ccy += lot_ccy
                    allocated_inr += lot_inr
                obj.div_ccy += lot_ccy
                obj.div_inr += lot_inr

    # Closing bar (31-Dec) & SBI closing rate
    close_bar = ohlc_store.get_close_on_or_before(ticker, rules.cy_end)
    close_sbi = fetch_sbi(rules.cy_end)

    # Build Table A3 lot-wise rows (90 sold + 26 held = 116 for CGI)
    a3_lots: list[TableA3LotRow] = []
    for s in cy_sold:
        sbi_a = fetch_sbi(s.acq_date)
        init_inr = r2(s.cost_bv * sbi_a.tt_buy)
        pk_bar = ohlc_store.get_peak_high(ticker, max(s.acq_date, rules.cy_start), s.sale_date)
        pk_sbi = fetch_sbi(pk_bar.bar_date)
        pk_inr = max(init_inr, r2(s.units * pk_bar.high * pk_sbi.tt_buy))
        sale_sbi = fetch_sbi(s.sale_date)
        sale_inr = r2(s.sale_proceeds * sale_sbi.tt_buy)
        a3_lots.append(
            TableA3LotRow(
                lot_id=s.lot_id,
                acq_date=s.acq_date,
                status="SOLD",
                plan_bucket=s.plan_bucket.value,
                units=s.units,
                unit_price_ccy=s.unit_price,
                cost_bv_ccy=s.cost_bv,
                sbi_acq_date=sbi_a.used_date,
                sbi_acq_rate=sbi_a.tt_buy,
                init_inr=init_inr,
                peak_date=pk_bar.bar_date,
                peak_high_ccy=pk_bar.high,
                peak_sbi_rate=pk_sbi.tt_buy,
                peak_inr=pk_inr,
                closing_ccy=Decimal("0"),
                closing_inr=Decimal("0"),
                div_ccy=s.div_ccy,
                div_inr=r2(s.div_inr),
                sale_ccy=s.sale_proceeds,
                sale_inr=sale_inr,
                note=s.notes,
            )
        )

    for o in cy_open:
        sbi_a = fetch_sbi(o.acq_date)
        init_inr = r2(o.rem_bv * sbi_a.tt_buy)
        pk_bar = ohlc_store.get_peak_high(ticker, max(o.acq_date, rules.cy_start), rules.cy_end)
        pk_sbi = fetch_sbi(pk_bar.bar_date)
        pk_inr = max(init_inr, r2(o.rem_units * pk_bar.high * pk_sbi.tt_buy))
        cls_ccy = o.rem_units * close_bar.close
        cls_inr = r2(cls_ccy * close_sbi.tt_buy)
        a3_lots.append(
            TableA3LotRow(
                lot_id=o.lot_id,
                acq_date=o.acq_date,
                status="HELD",
                plan_bucket=o.plan_bucket.value,
                units=o.rem_units,
                unit_price_ccy=o.unit_price,
                cost_bv_ccy=o.rem_bv,
                sbi_acq_date=sbi_a.used_date,
                sbi_acq_rate=sbi_a.tt_buy,
                init_inr=init_inr,
                peak_date=pk_bar.bar_date,
                peak_high_ccy=pk_bar.high,
                peak_sbi_rate=pk_sbi.tt_buy,
                peak_inr=pk_inr,
                closing_ccy=cls_ccy,
                closing_inr=cls_inr,
                div_ccy=o.div_ccy,
                div_inr=r2(o.div_inr),
                sale_ccy=Decimal("0"),
                sale_inr=Decimal("0"),
                note=o.notes,
            )
        )

    a3_lots.sort(key=lambda x: (x.acq_date, 0 if x.status == "SOLD" else 1, x.plan_bucket, x.lot_id))

    # Group Table A3 by (acq_date, status) for ITR-3 utility entry
    grp: dict[tuple[dt.date, str], list[TableA3LotRow]] = defaultdict(list)
    for row in a3_lots:
        grp[(row.acq_date, row.status)].append(row)
    a3_grouped: list[TableA3GroupedRow] = []
    for (adt, st) in sorted(grp.keys()):
        gl = grp[(adt, st)]
        g_ini = sum((x.init_inr for x in gl), Decimal("0"))
        g_pk = sum((x.peak_inr for x in gl), Decimal("0"))
        g_cls = sum((x.closing_inr for x in gl), Decimal("0"))
        g_div = sum((x.div_inr for x in gl), Decimal("0"))
        g_sale = sum((x.sale_inr for x in gl), Decimal("0"))
        pk_win = max(g_pk, g_sale) if (floor_peak_at_sale and st == "SOLD") else g_pk
        a3_grouped.append(
            TableA3GroupedRow(
                acq_date=adt,
                status=st,
                plans=sorted(set(x.plan_bucket for x in gl)),
                units=sum((x.units for x in gl), Decimal("0")),
                init_inr=g_ini,
                peak_inr=g_pk,
                peak_inr_winman=pk_win,
                closing_inr=g_cls,
                div_inr=g_div,
                sale_inr=g_sale,
                peak_date=gl[0].peak_date,
            )
        )

    # Build Table A2 Cash Ledger for CY (01-Jan to 31-Dec)
    prior_cash = sum(
        (t.cash_amount for t in data.transactions if t.tx_date < rules.cy_start),
        Decimal("0"),
    )
    running = prior_cash
    running_excl = prior_cash
    open_sbi_d = fetch_sbi(rules.cy_start)
    open_dec31_sbi = fetch_sbi(rules.cy_start - dt.timedelta(days=1))
    events: list[TableA2CashEvent] = [
        TableA2CashEvent(
            tx_date=rules.cy_start,
            description="Opening Cash carried forward",
            cash_flow_ccy=prior_cash,
            running_ccy=running,
            sbi_rate=open_sbi_d.tt_buy,
            running_inr=r2(running * open_sbi_d.tt_buy),
            flow_type="OPENING",
        )
    ]
    peak_incl = (rules.cy_start, running, r2(running * open_sbi_d.tt_buy))
    peak_excl = (rules.cy_start, running_excl, r2(running_excl * open_sbi_d.tt_buy))

    cy_cash_txs = [
        t
        for t in data.transactions
        if rules.cy_start <= t.tx_date <= rules.cy_end and t.cash_amount != 0
    ]
    cy_cash_txs.sort(
        key=lambda x: (
            x.tx_date,
            # Ensure SALE inflow precedes WIRE_OUT outflow & PURCHASE on same day!
            {TxType.SALE: 0, TxType.DIVIDEND_GROSS: 1, TxType.WHT: 2, TxType.WIRE_OUT: 3}.get(
                x.tx_type, 4
            ),
            x.tx_id,
        )
    )
    for t in cy_cash_txs:
        running = r2(running + t.cash_amount)
        sbi_ev = fetch_sbi(t.tx_date)
        run_inr = r2(running * sbi_ev.tt_buy)
        events.append(
            TableA2CashEvent(
                tx_date=t.tx_date,
                description=f"{t.tx_type.value} ({t.plan_bucket.value}) {t.reference}".strip(),
                cash_flow_ccy=t.cash_amount,
                running_ccy=running,
                sbi_rate=sbi_ev.tt_buy,
                running_inr=run_inr,
                flow_type=t.tx_type.value,
            )
        )
        if running > peak_incl[1]:
            peak_incl = (t.tx_date, running, run_inr)
        # Track operational cash separately (excluding pass-through SALE & matching WIRE_OUT)
        if t.tx_type not in (TxType.SALE, TxType.WIRE_OUT):
            running_excl = r2(running_excl + t.cash_amount)
            run_excl_inr = r2(running_excl * sbi_ev.tt_buy)
            if running_excl > peak_excl[1]:
                peak_excl = (t.tx_date, running_excl, run_excl_inr)

    a2_close_inr = r2(running * close_sbi.tt_buy)
    cy_div_ccy = sum((d.gross_ccy for d in dividends_all if d.in_cy_fa), Decimal("0"))
    cy_div_inr = sum((d.gross_fa_inr for d in dividends_all if d.in_cy_fa), Decimal("0"))
    cy_sale_ccy = sum((s.sale_proceeds for s in cy_sold), Decimal("0"))
    cy_sale_inr = sum((x.sale_inr for x in a3_lots if x.status == "SOLD"), Decimal("0"))

    a2 = TableA2Summary(
        opening_cash_ccy=prior_cash,
        opening_cash_inr=r2(prior_cash * open_dec31_sbi.tt_buy),
        closing_cash_ccy=running,
        closing_cash_inr=a2_close_inr,
        peak_cash_incl_wire_date=peak_incl[0],
        peak_cash_incl_wire_ccy=peak_incl[1],
        peak_cash_incl_wire_inr=peak_incl[2],
        peak_cash_excl_wire_date=peak_excl[0],
        peak_cash_excl_wire_ccy=peak_excl[1],
        peak_cash_excl_wire_inr=peak_excl[2],
        cy_gross_div_ccy=cy_div_ccy,
        cy_gross_div_inr=cy_div_inr,
        cy_sale_proceeds_ccy=cy_sale_ccy,
        cy_sale_proceeds_inr=cy_sale_inr,
        events=events,
    )

    # Build FY Schedule CG (Rule 115, exact calendar-day > 24m check!)
    fy_ledger = build_fifo_ledger(data, as_of_date=rules.fy_end)
    fy_sold = [s for s in fy_ledger.sold_matches if rules.fy_start <= s.sale_date <= rules.fy_end]
    cg_lots: list[CGLotRow] = []
    for s in fy_sold:
        r115_a_dt = prev_month_end(s.acq_date)
        r115_s_dt = prev_month_end(s.sale_date)
        sbi_a_r = fetch_sbi(r115_a_dt)
        sbi_s_r = fetch_sbi(r115_s_dt, force_prev_wd=use_prev_weekday_for_rule115_if_sat)
        cost_inr = r2(s.cost_bv * sbi_a_r.tt_buy)
        sale_inr = r2(s.sale_proceeds * sbi_s_r.tt_buy)
        # Indian law: 12m only for recognized Indian exchanges; 24m for foreign shares
        threshold = 12 if data.entity.is_indian_recognized_exchange else rules.foreign_share_ltcg_months
        is_lt = is_long_term_foreign_share(s.acq_date, s.sale_date, months=threshold)
        cg_lots.append(
            CGLotRow(
                lot_id=s.lot_id,
                acq_date=s.acq_date,
                sale_date=s.sale_date,
                plan_bucket=s.plan_bucket.value,
                holding_days=(s.sale_date - s.acq_date).days,
                classification="LTCG" if is_lt else "STCG",
                units=s.units,
                cost_bv_ccy=s.cost_bv,
                r115_acq_date=sbi_a_r.used_date,
                r115_acq_rate=sbi_a_r.tt_buy,
                cost_inr=cost_inr,
                sale_ccy=s.sale_proceeds,
                r115_sale_date=sbi_s_r.used_date,
                r115_sale_rate=sbi_s_r.tt_buy,
                sale_inr=sale_inr,
                gain_inr=sale_inr - cost_inr,
                bucket=advance_tax_bucket(s.sale_date, rules.fy_start),
            )
        )

    lt = [x for x in cg_lots if x.classification == "LTCG"]
    st = [x for x in cg_lots if x.classification == "STCG"]

    fy_divs = [d for d in dividends_all if d.in_fy_os]
    fy_os_gross_ccy = sum((d.gross_ccy for d in fy_divs), Decimal("0"))
    fy_os_gross_inr = sum((d.gross_r115_inr for d in fy_divs), Decimal("0"))
    fy_os_wht_ccy = sum((d.wht_ccy for d in fy_divs), Decimal("0"))
    fy_os_wht_inr = sum((d.wht_r115_inr for d in fy_divs), Decimal("0"))

    ftc_tax_in: Optional[Decimal] = None
    ftc_relief: Optional[Decimal] = None
    if average_tax_rate_pct is not None:
        ftc_tax_in = r0(fy_os_gross_inr * (average_tax_rate_pct / Decimal("100")))
        ftc_relief = min(r0(fy_os_wht_inr), ftc_tax_in)

    return ITR3Computation(
        assessment_year=assessment_year,
        rules=rules,
        a3_lots=a3_lots,
        a3_grouped=a3_grouped,
        a2=a2,
        cg_lots=cg_lots,
        dividends_all=dividends_all,
        sold_units=sum((s.units for s in cy_sold), Decimal("0")),
        held_units=sum((o.rem_units for o in cy_open), Decimal("0")),
        sold_bv_ccy=sum((s.cost_bv for s in cy_sold), Decimal("0")),
        held_bv_ccy=sum((o.rem_bv for o in cy_open), Decimal("0")),
        a3_init_inr=sum((x.init_inr for x in a3_lots), Decimal("0")),
        a3_peak_inr=sum((x.peak_inr for x in a3_lots), Decimal("0")),
        a3_close_inr=sum((x.closing_inr for x in a3_lots), Decimal("0")),
        a3_div_inr=sum((x.div_inr for x in a3_lots), Decimal("0")),
        a3_sale_inr=sum((x.sale_inr for x in a3_lots), Decimal("0")),
        ltcg_lots_count=len(lt),
        stcg_lots_count=len(st),
        ltcg_fvc_inr=sum((x.sale_inr for x in lt), Decimal("0")),
        ltcg_cost_inr=sum((x.cost_inr for x in lt), Decimal("0")),
        ltcg_gain_inr=sum((x.gain_inr for x in lt), Decimal("0")),
        stcg_fvc_inr=sum((x.sale_inr for x in st), Decimal("0")),
        stcg_cost_inr=sum((x.cost_inr for x in st), Decimal("0")),
        stcg_gain_inr=sum((x.gain_inr for x in st), Decimal("0")),
        fy_os_gross_ccy=fy_os_gross_ccy,
        fy_os_gross_inr=fy_os_gross_inr,
        fy_os_wht_ccy=fy_os_wht_ccy,
        fy_os_wht_inr=fy_os_wht_inr,
        ftc_tax_payable_india_inr=ftc_tax_in,
        ftc_relief_inr=ftc_relief,
        sbi_used=sbi_used,
        warnings=warnings,
    )
