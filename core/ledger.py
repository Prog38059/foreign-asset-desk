"""Pure Decimal FIFO Lot Matching Engine.

Supports:
- OPENING_SHARES, BUY, RSU_VEST (FMV-on-vest cost basis), DRIP
- SPLIT (ratio multiplier applied proportionally across open lots)
- SALE (strict FIFO per plan_bucket, preserving exact cost basis & dates)
- Snapshot queries: open lots as of any cutoff date (e.g. 31-Dec-2025, 31-Mar-2026)
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from core.schema import CanonicalCaseData, CanonicalTransaction, PlanBucket, TxType

Q2 = Decimal("0.01")
Q6 = Decimal("0.000001")


def r2(v: Decimal) -> Decimal:
    return v.quantize(Q2, rounding=ROUND_HALF_UP)


def r0(v: Decimal) -> Decimal:
    return v.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


@dataclass
class OpenLot:
    lot_id: str
    acq_date: dt.date
    plan_bucket: PlanBucket
    orig_units: Decimal
    rem_units: Decimal
    unit_price: Decimal
    rem_bv: Decimal
    is_drip: bool = False
    notes: str = ""
    # Populated by ITR-3 engine
    div_ccy: Decimal = Decimal("0")
    div_inr: Decimal = Decimal("0")


@dataclass
class SoldLotMatch:
    lot_id: str
    acq_date: dt.date
    sale_date: dt.date
    sale_trade_date: Optional[dt.date]
    plan_bucket: PlanBucket
    units: Decimal
    unit_price: Decimal
    cost_bv: Decimal
    sale_price: Decimal
    sale_proceeds: Decimal
    is_drip: bool = False
    sale_ref: str = ""
    notes: str = ""
    div_ccy: Decimal = Decimal("0")
    div_inr: Decimal = Decimal("0")


@dataclass
class LedgerResult:
    open_lots: list[OpenLot] = field(default_factory=list)
    sold_matches: list[SoldLotMatch] = field(default_factory=list)
    all_lots_history: list[OpenLot] = field(default_factory=list)
    split_warnings: list[str] = field(default_factory=list)


def _acquire_txs(txs: list[CanonicalTransaction]) -> list[CanonicalTransaction]:
    return [
        t
        for t in txs
        if t.tx_type
        in (TxType.OPENING_SHARES, TxType.BUY, TxType.RSU_VEST, TxType.DRIP)
    ]


def build_fifo_ledger(
    data: CanonicalCaseData,
    as_of_date: Optional[dt.date] = None,
) -> LedgerResult:
    """Runs FIFO matching strictly in chronological order up to `as_of_date`."""
    txs = sorted(
        [
            t
            for t in data.transactions
            if as_of_date is None or t.tx_date <= as_of_date
        ],
        key=lambda x: (x.tx_date, 0 if x.tx_type != TxType.SALE else 1, x.tx_id),
    )
    queues: dict[PlanBucket, list[OpenLot]] = {}
    sold_matches: list[SoldLotMatch] = []
    warnings: list[str] = []
    seq = 0

    for t in txs:
        if t.tx_type in (
            TxType.OPENING_SHARES,
            TxType.BUY,
            TxType.RSU_VEST,
            TxType.DRIP,
        ):
            seq += 1
            bv = t.book_value if t.book_value > 0 else r2(t.units * t.unit_price)
            lot = OpenLot(
                lot_id=f"L{seq:04d}",
                acq_date=t.tx_date,
                plan_bucket=t.plan_bucket,
                orig_units=t.units,
                rem_units=t.units,
                unit_price=t.unit_price,
                rem_bv=bv,
                is_drip=(t.tx_type == TxType.DRIP),
                notes=t.notes,
            )
            queues.setdefault(t.plan_bucket, []).append(lot)

        elif t.tx_type == TxType.SPLIT:
            ratio = t.units
            if ratio <= 0:
                raise ValueError(f"Invalid split ratio {ratio} on {t.tx_date}")
            warnings.append(
                f"Stock split ({ratio}x) applied on {t.tx_date.isoformat()} — verify corporate action notice."
            )
            for bkt, q in queues.items():
                if t.plan_bucket != PlanBucket.GENERAL and bkt != t.plan_bucket:
                    continue
                for lot in q:
                    if lot.rem_units > 0:
                        lot.rem_units = (lot.rem_units * ratio).quantize(Q6)
                        lot.unit_price = (lot.unit_price / ratio).quantize(Decimal("0.000001"))

        elif t.tx_type == TxType.SALE:
            need = t.units
            q = queues.get(t.plan_bucket, [])
            total_avail = sum((x.rem_units for x in q), Decimal("0"))
            if total_avail + Decimal("0.000002") < need:
                raise ValueError(
                    f"Insufficient {t.plan_bucket.value} units on {t.tx_date}: "
                    f"need {need}, available {total_avail}"
                )
            # Track exact gross proceeds allocation so sum == exact PDF gross proceeds!
            eligible_lots = [x for x in q if x.rem_units > 0]
            remaining_to_sell = need
            matched_rows: list[SoldLotMatch] = []
            for lot in eligible_lots:
                if remaining_to_sell <= 0:
                    break
                take = min(lot.rem_units, remaining_to_sell)
                if take == lot.rem_units:
                    take_bv = lot.rem_bv
                else:
                    take_bv = r2(lot.rem_bv * (take / lot.rem_units))
                lot.rem_units -= take
                lot.rem_bv -= take_bv
                remaining_to_sell -= take
                matched_rows.append(
                    SoldLotMatch(
                        lot_id=lot.lot_id,
                        acq_date=lot.acq_date,
                        sale_date=t.tx_date,
                        sale_trade_date=t.trade_date,
                        plan_bucket=t.plan_bucket,
                        units=take,
                        unit_price=lot.unit_price,
                        cost_bv=take_bv,
                        sale_price=t.unit_price,
                        sale_proceeds=take * t.unit_price,
                        is_drip=lot.is_drip,
                        sale_ref=t.reference,
                        notes=lot.notes,
                    )
                )
            sold_matches.extend(matched_rows)

    open_lots: list[OpenLot] = []
    for q in queues.values():
        for lot in q:
            if lot.rem_units > Decimal("0.0000005"):
                open_lots.append(lot)
    open_lots.sort(key=lambda x: (x.acq_date, x.plan_bucket.value, x.lot_id))
    sold_matches.sort(key=lambda x: (x.acq_date, x.plan_bucket.value, x.lot_id))
    return LedgerResult(
        open_lots=open_lots,
        sold_matches=sold_matches,
        split_warnings=warnings,
    )
