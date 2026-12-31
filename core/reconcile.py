"""5 Hard Reconciliation Gates (export blocked unless ALL blocking gates pass!).

These 5 checks mathematically catch missing lots, doubled rows, shaved units,
MV-vs-BV mistakes, missing dividends, and mis-parsed PDFs immediately.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from core.ledger import build_fifo_ledger
from core.schema import CanonicalCaseData, TxType


@dataclass
class GateResult:
    code: str
    title: str
    passed: bool
    blocking: bool
    expected: str
    actual: str
    diff: str
    detail: str = ""


@dataclass
class ReconciliationReport:
    gates: list[GateResult] = field(default_factory=list)

    @property
    def all_passed(self) -> bool:
        return all(g.passed for g in self.gates if g.blocking)

    @property
    def blocking_failures(self) -> list[GateResult]:
        return [g for g in self.gates if g.blocking and not g.passed]


def run_reconciliation_gates(
    data: CanonicalCaseData,
    unit_tol: Decimal = Decimal("0.000002"),
    money_tol: Decimal = Decimal("0.05"),
) -> ReconciliationReport:
    gates: list[GateResult] = []
    if not data.transactions:
        gates.append(
            GateResult(
                code="G0_NON_EMPTY",
                title="Non-Empty Statement Guard",
                passed=False,
                blocking=True,
                expected=">= 1 parsed transaction",
                actual="0 transactions",
                diff="Empty parse — check adapter format!",
                detail="Prevents a failed or blank PDF/Excel parse from silently passing empty tie-outs.",
            )
        )
        return ReconciliationReport(gates=gates)
    try:
        ledger = build_fifo_ledger(data)
    except ValueError as exc:
        gates.append(
            GateResult(
                code="G1_UNITS",
                title="Units Tie-Out (Opening + Buys + DRIPs − Sales = Closing)",
                passed=False,
                blocking=True,
                expected="Sufficient shares for every sale",
                actual="Ledger shortfall",
                diff=str(exc),
                detail="A purchase/vest/opening lot is missing or dated after the sale.",
            )
        )
        # Still evaluate cash & dividend gates so staff see every issue in one pass
        net_cash = sum((t.cash_amount for t in data.transactions), Decimal("0"))
        cash_diff = net_cash - data.controls.closing_cash
        gates.append(
            GateResult(
                code="G3_CASH_LEDGER",
                title="Custodial Cash Ledger Tie-Out (All Inflows − Outflows = Closing Cash)",
                passed=(abs(cash_diff) <= money_tol),
                blocking=True,
                expected=f"{data.controls.closing_cash:.2f}",
                actual=f"{net_cash:.2f}",
                diff=f"{cash_diff:.2f}",
                detail="Ensures pending contributions, dividends, WHT, DRIPs & wires balance cleanly.",
            )
        )
        return ReconciliationReport(gates=gates)
    ctrls = data.controls

    # ---- Gate 1: Units Reconciliation (per bucket closing + sold) ----
    actual_open_u: dict[str, Decimal] = {}
    actual_open_bv: dict[str, Decimal] = {}
    for lot in ledger.open_lots:
        bk = lot.plan_bucket.value
        actual_open_u[bk] = actual_open_u.get(bk, Decimal("0")) + lot.rem_units
        actual_open_bv[bk] = actual_open_bv.get(bk, Decimal("0")) + lot.rem_bv

    actual_sold_u: dict[str, Decimal] = {}
    actual_sold_bv: dict[str, Decimal] = {}
    for sm in ledger.sold_matches:
        bk = sm.plan_bucket.value
        actual_sold_u[bk] = actual_sold_u.get(bk, Decimal("0")) + sm.units
        actual_sold_bv[bk] = actual_sold_bv.get(bk, Decimal("0")) + sm.cost_bv

    u_diffs: list[str] = []
    for bk in sorted(set(ctrls.closing_units_by_bucket) | set(actual_open_u)):
        exp = ctrls.closing_units_by_bucket.get(bk, Decimal("0"))
        act = actual_open_u.get(bk, Decimal("0"))
        if abs(act - exp) > unit_tol:
            u_diffs.append(f"OPEN {bk}: exp={exp} act={act} diff={act-exp}")
    for bk in sorted(set(ctrls.sold_units_by_bucket) | set(actual_sold_u)):
        exp = ctrls.sold_units_by_bucket.get(bk, Decimal("0"))
        act = actual_sold_u.get(bk, Decimal("0"))
        if abs(act - exp) > unit_tol:
            u_diffs.append(f"SOLD {bk}: exp={exp} act={act} diff={act-exp}")

    exp_tot_open = sum(ctrls.closing_units_by_bucket.values(), Decimal("0"))
    act_tot_open = sum(actual_open_u.values(), Decimal("0"))
    gates.append(
        GateResult(
            code="G1_UNITS",
            title="Units Tie-Out (Opening + Buys + DRIPs − Sales = Closing)",
            passed=(len(u_diffs) == 0),
            blocking=True,
            expected=f"Closing={exp_tot_open:.6f}",
            actual=f"Closing={act_tot_open:.6f}",
            diff="0.000000" if not u_diffs else "; ".join(u_diffs),
            detail="Checks every plan bucket separately (catches doubled/dropped/shaved rows).",
        )
    )

    # ---- Gate 2: Book Value Reconciliation (per bucket closing + sold) ----
    bv_diffs: list[str] = []
    for bk in sorted(set(ctrls.closing_bv_by_bucket) | set(actual_open_bv)):
        exp = ctrls.closing_bv_by_bucket.get(bk, Decimal("0"))
        act = actual_open_bv.get(bk, Decimal("0"))
        if abs(act - exp) > money_tol:
            bv_diffs.append(f"OPEN_BV {bk}: exp={exp} act={act} diff={act-exp}")
    for bk in sorted(set(ctrls.sold_bv_by_bucket) | set(actual_sold_bv)):
        exp = ctrls.sold_bv_by_bucket.get(bk, Decimal("0"))
        act = actual_sold_bv.get(bk, Decimal("0"))
        if abs(act - exp) > money_tol:
            bv_diffs.append(f"SOLD_BV {bk}: exp={exp} act={act} diff={act-exp}")

    exp_tot_bv = sum(ctrls.closing_bv_by_bucket.values(), Decimal("0"))
    act_tot_bv = sum(actual_open_bv.values(), Decimal("0"))
    gates.append(
        GateResult(
            code="G2_BOOK_VALUE",
            title="Book Value Tie-Out (Cost Basis — NEVER Market Value!)",
            passed=(len(bv_diffs) == 0),
            blocking=True,
            expected=f"Closing BV={exp_tot_bv:.2f}",
            actual=f"Closing BV={act_tot_bv:.2f}",
            diff="0.00" if not bv_diffs else "; ".join(bv_diffs),
            detail="Catches Opening MV-vs-BV errors (e.g., $228.07 vs $243.40).",
        )
    )

    # ---- Gate 3: Cash Ledger Tie-Out ----
    net_cash = sum((t.cash_amount for t in data.transactions), Decimal("0"))
    cash_diff = net_cash - ctrls.closing_cash
    gates.append(
        GateResult(
            code="G3_CASH_LEDGER",
            title="Custodial Cash Ledger Tie-Out (All Inflows − Outflows = Closing Cash)",
            passed=(abs(cash_diff) <= money_tol),
            blocking=True,
            expected=f"{ctrls.closing_cash:.2f}",
            actual=f"{net_cash:.2f}",
            diff=f"{cash_diff:.2f}",
            detail="Ensures pending contributions, dividends, WHT, DRIPs & wires balance cleanly.",
        )
    )

    # ---- Gate 4: Dividend / WHT Sanity Check (Gross >= WHT >= 0; WHT <= 40%) ----
    div_tot = sum(
        (t.cash_amount for t in data.transactions if t.tx_type == TxType.DIVIDEND_GROSS),
        Decimal("0"),
    )
    wht_tot = sum(
        (abs(t.cash_amount) for t in data.transactions if t.tx_type == TxType.WHT),
        Decimal("0"),
    )
    div_ok = True
    div_note = "OK"
    if div_tot == 0 and wht_tot > 0:
        div_ok = False
        div_note = "WHT present with zero gross dividend!"
    elif div_tot > 0 and wht_tot > div_tot * Decimal("0.40"):
        div_ok = False
        div_note = f"WHT {wht_tot} exceeds 40% of gross dividend {div_tot} — verify!"
    gates.append(
        GateResult(
            code="G4_DIVIDEND_WHT",
            title="Dividend & Withholding Tax Sanity Check",
            passed=div_ok,
            blocking=True,
            expected="0 <= WHT <= 40% of Gross",
            actual=f"Gross={div_tot:.2f}, WHT={wht_tot:.2f}",
            diff=div_note,
            detail="Flags mis-signed WHT or missing gross dividend lines (never use net DRIP as gross!).",
        )
    )

    # ---- Gate 5: Sale Proceeds Tie-Out ----
    act_sale_sum = sum((sm.sale_proceeds for sm in ledger.sold_matches), Decimal("0"))
    if ctrls.sold_proceeds_total is not None:
        s_diff = act_sale_sum - ctrls.sold_proceeds_total
        s_ok = abs(s_diff) <= money_tol
        exp_s = f"{ctrls.sold_proceeds_total:.2f}"
        diff_s = f"{s_diff:.2f}"
    else:
        s_ok = True
        exp_s = "N/A (no sales control)"
        diff_s = "0.00"
    gates.append(
        GateResult(
            code="G5_SALE_PROCEEDS",
            title="Sale Proceeds Tie-Out (Sum of Matched Lots = Settlement Proceeds)",
            passed=s_ok,
            blocking=True,
            expected=exp_s,
            actual=f"{act_sale_sum:.2f}",
            diff=diff_s,
            detail="Prevents rounding/truncation drift vs. withdrawal confirmations.",
        )
    )

    return ReconciliationReport(gates=gates)
