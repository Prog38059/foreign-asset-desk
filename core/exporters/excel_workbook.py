"""9-Tab Formula-Linked Excel Audit Workbook Exporter (openpyxl)."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.fastds_engine import FASTDSValuationResult
from core.itr3_engine import ITR3Computation
from core.ledger import r0
from core.reconcile import ReconciliationReport
from core.schema import CaseFile

NAVY = "1B365D"
SLATE = "EBF1F6"
GREEN_BG = "E6F4EA"
AMBER_BG = "FEF7E0"
RED_BG = "FCE8E6"

THIN = Side(border_style="thin", color="CBD5E1")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _style_header(ws, row: int, ncols: int) -> None:
    fill = PatternFill("solid", fgColor=NAVY)
    font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    for c in range(1, ncols + 1):
        cell = ws.cell(row, c)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = BORDER
    ws.row_dimensions[row].height = 28


def _style_title(ws, title: str, subtitle: str, ncols: int) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(ncols, 2))
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(ncols, 2))
    t = ws.cell(1, 1, title)
    t.font = Font(name="Calibri", size=13, bold=True, color=NAVY)
    s = ws.cell(2, 1, subtitle)
    s.font = Font(name="Calibri", size=9.5, italic=True, color="475569")
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 18


def _autofit(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _dec(v: Decimal | None) -> float:
    return float(v) if v is not None else 0.0


def export_excel_workbook(
    cf: CaseFile,
    comp: ITR3Computation,
    recon: ReconciliationReport,
    fastds: Optional[FASTDSValuationResult],
    out_path: Path,
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ent = cf.data.entity
    ccy = ent.quote_currency.value

    # Tab 1: Executive Summary
    ws1 = wb.active
    ws1.title = "1_Executive_Summary"
    _style_title(
        ws1,
        f"ForeignAssetDesk — AY {cf.assessment_year} Verification Pack ({cf.client_label})",
        f"WP Ref: {cf.wp_ref or 'N/A'} | Status: {cf.status.value} v{cf.version} | Governing Law: {cf.governing_act} | Prepared: {cf.prepared_by or '-'} | Reviewed: {cf.reviewed_by or '-'}",
        4,
    )
    rows1 = [
        ("Issuer (Table A3)", f"{ent.issuer_name} ({ent.issuer_country}) — {ent.ticker} / {ent.exchange}"),
        ("Custodian (Table A2)", f"{ent.custodian_name} ({ent.custodian_country}) — A/c {ent.account_number}"),
        ("Statement Currency", f"{ccy} (never inferred from country)"),
        ("All 5 Reconciliation Gates", "PASS" if recon.all_passed else "FAIL — DO NOT FILE"),
        ("Table A3 Utility Rows / Lots", f"{len(comp.a3_grouped)} rows / {len(comp.a3_lots)} lots"),
        ("Table A3 Initial Value (₹)", _dec(comp.a3_init_inr)),
        ("Table A3 Peak Value (₹, Winman Floor)", _dec(sum((g.peak_inr_winman for g in comp.a3_grouped), Decimal("0")))),
        ("Table A3 Closing Value (₹)", _dec(comp.a3_close_inr)),
        ("Table A3 Gross Dividend CY (₹)", _dec(comp.a3_div_inr)),
        ("Table A3 Sale Proceeds CY (₹)", _dec(comp.a3_sale_inr)),
        ("Table A2 Opening Cash", f"{ccy} {comp.a2.opening_cash_ccy:.2f} (₹{comp.a2.opening_cash_inr:,.2f})"),
        ("Table A2 Closing Cash", f"{ccy} {comp.a2.closing_cash_ccy:.2f} (₹{comp.a2.closing_cash_inr:,.2f})"),
        ("Table A2 Peak (Incl. Wire)", f"{ccy} {comp.a2.peak_cash_incl_wire_ccy:.2f} on {comp.a2.peak_cash_incl_wire_date} (₹{comp.a2.peak_cash_incl_wire_inr:,.2f})"),
        ("Table A2 Peak (Excl. Wire)", f"{ccy} {comp.a2.peak_cash_excl_wire_ccy:.2f} on {comp.a2.peak_cash_excl_wire_date} (₹{comp.a2.peak_cash_excl_wire_inr:,.2f})"),
        ("Schedule CG — LTCG Gain (₹)", _dec(comp.ltcg_gain_inr)),
        ("Schedule CG — STCG Gain (₹)", _dec(comp.stcg_gain_inr)),
        ("Cross-Schedule FX Diff (A3 Sale − CG FVC)", _dec(comp.a3_sale_inr - (comp.ltcg_fvc_inr + comp.stcg_fvc_inr))),
        ("Schedule OS Gross Dividend FY (₹, Rule 115)", _dec(comp.fy_os_gross_inr)),
        ("Foreign WHT Paid FY (₹, Rule 115)", _dec(comp.fy_os_wht_inr)),
        ("Rule 128(5) FTC Relief (₹)", _dec(comp.ftc_relief_inr) if comp.ftc_relief_inr is not None else "Enter avg tax rate %"),
    ]
    ws1.append([])
    ws1.append(["Metric", "Value"])
    _style_header(ws1, 4, 2)
    for k, v in rows1:
        ws1.append([k, v])
        r = ws1.max_row
        ws1.cell(r, 1).font = Font(name="Calibri", size=10, bold=True)
        c2 = ws1.cell(r, 2)
        if isinstance(v, float):
            c2.number_format = "#,##0.00"
        if k == "All 5 Reconciliation Gates":
            c2.fill = PatternFill("solid", fgColor=GREEN_BG if recon.all_passed else RED_BG)
            c2.font = Font(name="Calibri", size=10, bold=True)
        ws1.cell(r, 1).border = BORDER
        c2.border = BORDER
    _autofit(ws1, [44, 58])

    # Tab 2: Table A3 Utility (Grouped by Date & Status)
    ws2 = wb.create_sheet("2_FA_A3_ByDate_UTILITY")
    headers2 = [
        "Country Name", "Name", "Address", "Zip code", "Nature",
        "Date of acquiring interest", "Initial value (Rs.)",
        "Peak value (Rs.)", "Closing value (Rs.)", "Gross Income received",
        "Proceeds from Sale/Redemption", "Status", "Units", "Plans", "Peak Date",
    ]
    _style_title(
        ws2,
        "Schedule FA Table A3 — Ready to Enter in ITR-3 / Winman Utility",
        f"Cols A:K match Winman exactly. Rounded INR shown; CY {comp.rules.cy_start.year} exact-date SBI TTBR.",
        len(headers2),
    )
    ws2.append([])
    ws2.append(headers2)
    _style_header(ws2, 4, len(headers2))
    for g in comp.a3_grouped:
        pk = g.peak_inr_winman if cf.use_exact_peak_floor_sale else g.peak_inr
        ws2.append([
            ent.issuer_country, ent.issuer_name, ent.issuer_address, ent.issuer_zip, ent.issuer_nature,
            g.acq_date.strftime("%d-%b-%Y"), int(r0(g.init_inr)), int(r0(pk)),
            int(r0(g.closing_inr)), int(r0(g.div_inr)), int(r0(g.sale_inr)),
            g.status, float(g.units), ", ".join(g.plans), g.peak_date.isoformat(),
        ])
    end2 = ws2.max_row
    tot_row = ["TOTAL", "", "", "", "", "",
               f"=SUM(G5:G{end2})", f"=SUM(H5:H{end2})", f"=SUM(I5:I{end2})",
               f"=SUM(J5:J{end2})", f"=SUM(K5:K{end2})", "", f"=SUM(M5:M{end2})", "", ""]
    ws2.append(tot_row)
    tr = ws2.max_row
    for c in range(1, len(headers2) + 1):
        cell = ws2.cell(tr, c)
        cell.fill = PatternFill("solid", fgColor=SLATE)
        cell.font = Font(name="Calibri", size=10, bold=True)
        cell.border = BORDER
    for r in range(5, end2 + 2):
        for c in (7, 8, 9, 10, 11):
            ws2.cell(r, c).number_format = "#,##0"
        ws2.cell(r, 13).number_format = "0.000000"
    _autofit(ws2, [12, 14, 38, 10, 12, 15, 14, 14, 14, 14, 16, 8, 13, 24, 12])

    # Tab 3: Table A3 Lot-wise
    ws3 = wb.create_sheet("3_FA_A3_Lotwise")
    headers3 = [
        "Lot ID", "Acq Date", "Status", "Plan Bucket", "Units", f"Unit Price ({ccy})",
        f"Cost BV ({ccy})", "SBI Acq Date", "SBI Acq Rate", "Initial (₹)",
        "Peak Date", f"Peak High ({ccy})", "Peak SBI Rate", "Peak (₹)",
        f"Closing ({ccy})", "Closing (₹)", f"Div ({ccy})", "Div (₹)",
        f"Sale ({ccy})", "Sale (₹)",
    ]
    _style_title(ws3, f"Schedule FA Table A3 — Lot-wise Exact Decimal Audit ({len(comp.a3_lots)} Lots)", "Exact FIFO lots before grouping by (acq_date, status).", len(headers3))
    ws3.append([])
    ws3.append(headers3)
    _style_header(ws3, 4, len(headers3))
    for x in comp.a3_lots:
        ws3.append([
            x.lot_id, x.acq_date.isoformat(), x.status, x.plan_bucket, float(x.units),
            float(x.unit_price_ccy), float(x.cost_bv_ccy), x.sbi_acq_date.isoformat(),
            float(x.sbi_acq_rate), float(x.init_inr), x.peak_date.isoformat(),
            float(x.peak_high_ccy), float(x.peak_sbi_rate), float(x.peak_inr),
            float(x.closing_ccy), float(x.closing_inr), float(x.div_ccy), float(x.div_inr),
            float(x.sale_ccy), float(x.sale_inr),
        ])
    e3 = ws3.max_row
    ws3.append(["TOTAL", "", "", "", f"=SUM(E5:E{e3})", "", f"=SUM(G5:G{e3})", "", "",
                f"=SUM(J5:J{e3})", "", "", "", f"=SUM(N5:N{e3})", f"=SUM(O5:O{e3})",
                f"=SUM(P5:P{e3})", f"=SUM(Q5:Q{e3})", f"=SUM(R5:R{e3})", f"=SUM(S5:S{e3})", f"=SUM(T5:T{e3})"])
    for c in range(1, len(headers3) + 1):
        ws3.cell(e3 + 1, c).fill = PatternFill("solid", fgColor=SLATE)
        ws3.cell(e3 + 1, c).font = Font(name="Calibri", size=10, bold=True)
    _autofit(ws3, [9, 12, 8, 15, 12, 12, 12, 12, 10, 13, 12, 12, 10, 13, 12, 13, 10, 11, 12, 13])

    # Tab 4: Table A2 Custodial Account
    ws4 = wb.create_sheet("4_FA_A2_Custodial_Account")
    headers4 = ["Date", "Flow Type", "Description", f"Cash Flow ({ccy})", f"Running ({ccy})", "SBI TTBR", "Running (₹)"]
    _style_title(ws4, "Schedule FA Table A2 — Custodial Account Cash Ledger", f"{ent.custodian_name} ({ent.custodian_country}) | A/c {ent.account_number} | Open: {ent.account_open_date.isoformat()}", len(headers4))
    ws4.append([])
    ws4.append(headers4)
    _style_header(ws4, 4, len(headers4))
    for ev in comp.a2.events:
        ws4.append([
            ev.tx_date.isoformat(), ev.flow_type, ev.description,
            float(ev.cash_flow_ccy), float(ev.running_ccy), float(ev.sbi_rate), float(ev.running_inr),
        ])
    ws4.append([])
    ws4.append(["Summary — Peak (Incl. Wire)", "", comp.a2.peak_cash_incl_wire_date.isoformat(), "", float(comp.a2.peak_cash_incl_wire_ccy), "", float(comp.a2.peak_cash_incl_wire_inr)])
    ws4.append(["Summary — Peak (Excl. Wire)", "", comp.a2.peak_cash_excl_wire_date.isoformat(), "", float(comp.a2.peak_cash_excl_wire_ccy), "", float(comp.a2.peak_cash_excl_wire_inr)])
    ws4.append(["Summary — Closing Balance", "", comp.rules.cy_end.isoformat(), "", float(comp.a2.closing_cash_ccy), "", float(comp.a2.closing_cash_inr)])
    _autofit(ws4, [13, 16, 46, 16, 16, 11, 16])

    # Tab 5: Schedule CG (Rule 115)
    ws5 = wb.create_sheet("5_CG_Rule115")
    headers5 = [
        "Lot ID", "Acq Date", "Sale Date", "Plan Bucket", "Days", "Class",
        "Units", f"Cost ({ccy})", "R115 Acq Date", "R115 Acq Rate", "Cost (₹)",
        f"Sale ({ccy})", "R115 Sale Date", "R115 Sale Rate", "FVC (₹)", "Gain (₹)", "Adv Tax Bucket",
    ]
    _style_title(ws5, "Schedule CG — Capital Gains (Rule 115 Preceding Month-End SBI TTBR)", "Foreign shares: strictly > 24 calendar months = LTCG (s. 2(42A) / s. 112(1)(a) 12.5% without indexation).", len(headers5))
    ws5.append([])
    ws5.append(headers5)
    _style_header(ws5, 4, len(headers5))
    for x in comp.cg_lots:
        ws5.append([
            x.lot_id, x.acq_date.isoformat(), x.sale_date.isoformat(), x.plan_bucket,
            x.holding_days, x.classification, float(x.units), float(x.cost_bv_ccy),
            x.r115_acq_date.isoformat(), float(x.r115_acq_rate), float(x.cost_inr),
            float(x.sale_ccy), x.r115_sale_date.isoformat(), float(x.r115_sale_rate),
            float(x.sale_inr), float(x.gain_inr), x.bucket,
        ])
    e5 = ws5.max_row
    if e5 >= 5:
        ws5.append(["TOTAL", "", "", "", "", "", f"=SUM(G5:G{e5})", f"=SUM(H5:H{e5})", "", "",
                    f"=SUM(K5:K{e5})", f"=SUM(L5:L{e5})", "", "", f"=SUM(O5:O{e5})", f"=SUM(P5:P{e5})", ""])
        for c in range(1, len(headers5) + 1):
            ws5.cell(e5 + 1, c).fill = PatternFill("solid", fgColor=SLATE)
            ws5.cell(e5 + 1, c).font = Font(name="Calibri", size=10, bold=True)
    _autofit(ws5, [9, 12, 12, 15, 7, 7, 12, 12, 13, 10, 13, 12, 13, 10, 13, 13, 22])

    # Tab 6: Dividends / OS / FTC
    ws6 = wb.create_sheet("6_Dividends_OS_FSI_TR_Form67")
    headers6 = [
        "Pay Date", "Ex-Div Date", f"Gross ({ccy})", f"WHT ({ccy})", f"Net ({ccy})",
        "Exact SBI", "FA Gross (₹)", "R115 Date", "R115 Rate", "OS Gross (₹)",
        "OS WHT (₹)", "In CY FA", "In FY OS", "Adv Tax Bucket",
    ]
    _style_title(ws6, "Dividends — Schedule FA (CY) vs Schedule OS / FSI / TR / Form 67 (FY)", "Rule 115 governs Schedule OS; Rule 128(5) FTC = lower of foreign WHT or Indian tax payable on that income.", len(headers6))
    ws6.append([])
    ws6.append(headers6)
    _style_header(ws6, 4, len(headers6))
    for d in comp.dividends_all:
        ws6.append([
            d.pay_date.isoformat(), d.ex_div_date.isoformat() if d.ex_div_date else "",
            float(d.gross_ccy), float(d.wht_ccy), float(d.net_ccy),
            float(d.exact_sbi_rate), float(d.gross_fa_inr), d.r115_date.isoformat(),
            float(d.r115_rate), float(d.gross_r115_inr), float(d.wht_r115_inr),
            "YES" if d.in_cy_fa else "NO", "YES" if d.in_fy_os else "NO", d.os_bucket,
        ])
    _autofit(ws6, [12, 12, 11, 10, 10, 10, 12, 12, 10, 12, 12, 9, 9, 22])

    # Tab 7: SBI FX Audit
    ws7 = wb.create_sheet("7_SBI_TTBR_Audit")
    headers7 = ["Key", "Requested Date", "Used Date", "Exact", "TT Buy (₹)", "Reference Page Label", "Source URL"]
    _style_title(ws7, "SBI TT Buying Rate Audit Trail", "Pre-Dec-2023 SBI PDFs put ₹10–20L reference table on Page 2; Dec-2023+ put it on Page 1.", len(headers7))
    ws7.append([])
    ws7.append(headers7)
    _style_header(ws7, 4, len(headers7))
    for k, sr in sorted(comp.sbi_used.items()):
        ws7.append([
            k, sr.requested_date.isoformat(), sr.used_date.isoformat(),
            "YES" if sr.exact else "PREV WD", float(sr.tt_buy), sr.pdf_page_label, sr.source_url,
        ])
    _autofit(ws7, [20, 14, 14, 10, 11, 24, 58])

    # Tab 8: Reconciliation Gates
    ws8 = wb.create_sheet("8_Reconciliation_Gates")
    headers8 = ["Code", "Check", "Status", "Blocking", "Expected", "Actual", "Difference", "Detail"]
    _style_title(ws8, "5 Hard Reconciliation Gates", "All blocking gates must PASS before utility entry.", len(headers8))
    ws8.append([])
    ws8.append(headers8)
    _style_header(ws8, 4, len(headers8))
    for g in recon.gates:
        ws8.append([g.code, g.title, "PASS" if g.passed else "FAIL", "YES" if g.blocking else "NO", g.expected, g.actual, g.diff, g.detail])
        ws8.cell(ws8.max_row, 3).fill = PatternFill("solid", fgColor=GREEN_BG if g.passed else RED_BG)
    _autofit(ws8, [16, 44, 10, 10, 22, 22, 26, 46])

    # Tab 9: FAST-DS 2026
    ws9 = wb.create_sheet("9_FASTDS_2026_Check")
    _style_title(ws9, "FAST-DS Scheme 2026 — Valuation & BMA ₹20L Relief Check", "Reference: CBDT Supplementary FAQ Q.55 (30-Mar-2026 FBIL rate) & extended deadline 31-Jan-2027.", 3)
    ws9.append([])
    ws9.append(["Field", "Value", "Note"])
    _style_header(ws9, 4, 3)
    if fastds:
        for k, v, n in [
            ("Valuation Date", fastds.valuation_date.isoformat(), "31-Mar-2026 statutory snapshot"),
            ("Filing Deadline", fastds.deadline.isoformat(), fastds.deadline_note),
            ("FBIL FX Rate Used", float(fastds.fx_rate_used), f"INR per {fastds.currency} (FAQ Q.55)"),
            ("Units Held on 31-Mar-2026", float(fastds.units_on_val_date), "FIFO open units"),
            (f"Cost Basis ({fastds.currency})", float(fastds.cost_bv_ccy), "Historical cost"),
            (f"Market Price ({fastds.currency})", float(fastds.market_price_ccy), "Close on/before 31-Mar-2026"),
            (f"Market Value ({fastds.currency})", float(fastds.market_value_ccy), "Units × Close"),
            (f"Cash Balance ({fastds.currency})", float(fastds.cash_on_val_date_ccy), "Pending cash"),
            ("Asset Value (₹)", float(fastds.total_inr), "Total × FBIL FX rate"),
            ("Other Foreign Movable Assets (₹)", float(fastds.other_foreign_movable_assets_inr), "User-supplied"),
            ("Aggregate Movable Assets (₹)", float(fastds.aggregate_movable_assets_inr), "Compared vs ₹20L BMA cap"),
            ("BMA ₹20L Movable Relief", "YES" if fastds.bma_20l_relief_applies else "NO", "Assets ONLY — never excuses undisclosed income!"),
            ("FAST-DS Category", fastds.category_hint, fastds.note),
        ]:
            ws9.append([k, v, n])
    else:
        ws9.append(["Status", "Not applicable for this AY", ""])
    _autofit(ws9, [34, 28, 62])

    wb.save(out_path)
    return out_path
