"""9-Tab Big-4-Style Formula-Linked Excel Audit Workbook Exporter (openpyxl).

Matches the verified working-paper layout dynamically for ANY client, ticker,
currency, or Assessment Year:
- Multi-tone Navy / Slate / Teal headers, freeze panes, auto-filters
- True Excel date cells (dd-mmm-yyyy) & Indian numeric formatting
- Live cross-sheet formulas (SUMIFS, SUMIF, COUNTIF, ROUND, MAX, MIN, HYPERLINK)
- Green HELD / LTCG highlights, amber SOLD / quirk / PREV WD highlights
- Auto-computed prior-year 31-Dec snapshots + FAST-DS 2026 BMA ₹20L check
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.exporters.helpers import (
    PriorYearSnapshot,
    compute_prior_year_snapshots,
    fy_quarter_labels,
    sbi_page_short,
)
from core.fastds_engine import FASTDSValuationResult
from core.fx_market import MarketOHLCStore, SBIRateStore
from core.itr3_engine import ITR3Computation
from core.reconcile import ReconciliationReport
from core.schema import CaseFile

NAVY = "1B365D"
SLATE = "2C5282"
TEAL = "0F766E"
SUB_BG = "EBF1F6"
TOT_BG = "DBEAFE"
HELD_BG = "ECFDF5"
WARN_BG = "FEF3C7"
RED_BG = "FEE2E2"
INPUT_BG = "EFF6FF"
ALT_BG = "F8FAFC"

THIN = Side(border_style="thin", color="CBD5E1")
MED_NAVY = Side(border_style="medium", color=NAVY)
BDR = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
TOT_BDR = Border(left=THIN, right=THIN, top=MED_NAVY, bottom=MED_NAVY)

FILL_NAVY = PatternFill("solid", fgColor=NAVY)
FILL_SLATE = PatternFill("solid", fgColor=SLATE)
FILL_TEAL = PatternFill("solid", fgColor=TEAL)
FILL_TOT = PatternFill("solid", fgColor=TOT_BG)
FILL_HELD = PatternFill("solid", fgColor=HELD_BG)
FILL_WARN = PatternFill("solid", fgColor=WARN_BG)
FILL_RED = PatternFill("solid", fgColor=RED_BG)
FILL_INPUT = PatternFill("solid", fgColor=INPUT_BG)
FILL_ALT = PatternFill("solid", fgColor=ALT_BG)

F_HDR = Font(name="Calibri", size=9.5, bold=True, color="FFFFFF")
F_TXT = Font(name="Calibri", size=9.5, color="0F172A")
F_BOLD = Font(name="Calibri", size=9.5, bold=True, color="0F172A")
F_TOT = Font(name="Calibri", size=9.5, bold=True, color=NAVY)
F_LINK = Font(name="Calibri", size=9, color="1D4ED8", underline="single")
F_INPUT = Font(name="Calibri", size=9.5, bold=True, color="1E3A8A")
F_SEC = Font(name="Calibri", size=10.5, bold=True, color=NAVY)

DT_FMT = "dd-mmm-yyyy"
INR0 = "#,##0"
INR2 = "#,##0.00"
U6 = "0.000000"


def _banner(ws, title: str, subtitle: str, ncols: int) -> None:
    span = max(ncols, 2)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=span)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=span)
    c1 = ws.cell(1, 1, title)
    c1.fill = FILL_NAVY
    c1.font = Font(name="Calibri", size=12.5, bold=True, color="FFFFFF")
    c1.alignment = Alignment(vertical="center", indent=1)
    c2 = ws.cell(2, 1, subtitle)
    c2.fill = PatternFill("solid", fgColor=SUB_BG)
    c2.font = Font(name="Calibri", size=9, italic=True, color="334155")
    c2.alignment = Alignment(vertical="center", indent=1)
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 18


def _style_hdr_row(ws, row: int, ncols: int, fill=FILL_NAVY, height: int = 26) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row, c)
        cell.fill = fill
        cell.font = F_HDR
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = BDR
    ws.row_dimensions[row].height = height


def _style_tot_row(ws, row: int, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row, c)
        cell.fill = FILL_TOT
        cell.font = F_TOT
        cell.border = TOT_BDR


def _widths(ws, widths: list[int]) -> None:
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w


def _setup_print(ws, landscape: bool = True) -> None:
    ws.views.sheetView[0].showGridLines = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if landscape else ws.ORIENTATION_PORTRAIT
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _d(v: Decimal | None) -> float:
    return float(v) if v is not None else 0.0


def export_excel_workbook(
    cf: CaseFile,
    comp: ITR3Computation,
    recon: ReconciliationReport,
    fastds: Optional[FASTDSValuationResult],
    out_path: Path,
    sbi_store: Optional[SBIRateStore] = None,
    ohlc_store: Optional[MarketOHLCStore] = None,
    prior_snapshots: Optional[list[PriorYearSnapshot]] = None,
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if prior_snapshots is None:
        prior_snapshots = compute_prior_year_snapshots(cf, sbi_store, ohlc_store)

    wb = openpyxl.Workbook()
    ent = cf.data.entity
    ccy = ent.quote_currency.value

    # Create all 9 tabs upfront in canonical order
    ws1 = wb.active
    ws1.title = "1_Audit_Report_&_Guide"
    ws2 = wb.create_sheet("2_FA_A3_ByDate_UTILITY")
    ws3 = wb.create_sheet("3_FA_A3_Lotwise")
    ws4 = wb.create_sheet("4_FA_A2_Custodial_Account")
    ws5 = wb.create_sheet("5_CG_Rule115")
    ws6 = wb.create_sheet("6_Dividends_OS_FSI_TR_Form67")
    ws7 = wb.create_sheet("7_SBI_TTBR_&_Price_Audit")
    ws8 = wb.create_sheet("8_Reconciliation_Gates")
    ws9 = wb.create_sheet("9_Prior_Years_&_FASTDS_Check")

    # ================= TAB 7: SBI TTBR AUDIT =================
    h7 = ["Lookup Key", "Requested Date", "Used Date", "Exact Match", "TT Buy (₹)", "Ref Page", "Raw SBI PDF Source"]
    _banner(
        ws7,
        "State Bank of India (SBI) TT Buying Rate Audit Trail — ₹10–20 Lakhs Reference Page",
        "Dec-2023 page-order swap: PDFs ≤ 30-Nov-2023 show ₹10–20L Reference on Page 2; Dec-2023+ show it on Page 1. Click PDF links to inspect originals.",
        len(h7),
    )
    ws7.append([])
    for c, htxt in enumerate(h7, 1):
        ws7.cell(4, c, htxt)
    _style_hdr_row(ws7, 4, len(h7), FILL_NAVY)

    # Deduplicate by (currency, used_date) preserving earliest requested note
    seen_sbi: dict[str, object] = {}
    for k, sr in sorted(comp.sbi_used.items()):
        seen_sbi[k] = sr
    r7 = 5
    for k, sr in seen_sbi.items():
        ws7.cell(r7, 1, k).font = F_TXT
        cd1 = ws7.cell(r7, 2, sr.requested_date)
        cd1.number_format = DT_FMT
        cd2 = ws7.cell(r7, 3, sr.used_date)
        cd2.number_format = DT_FMT
        ce = ws7.cell(r7, 4, "YES" if sr.exact else "PREV WD")
        ce.alignment = Alignment(horizontal="center")
        cr = ws7.cell(r7, 5, float(sr.tt_buy))
        cr.number_format = INR2
        cp = ws7.cell(r7, 6, f"{sbi_page_short(sr.pdf_page_label)} — {sr.pdf_page_label}")
        if sr.source_url:
            cl = ws7.cell(r7, 7, f'=HYPERLINK("{sr.source_url}","{sr.used_date.isoformat()}.pdf")')
            cl.font = F_LINK
        else:
            ws7.cell(r7, 7, "Manual Override").font = F_TXT
        row_fill = FILL_WARN if not sr.exact else (FILL_ALT if r7 % 2 == 0 else None)
        for c in range(1, 8):
            cell = ws7.cell(r7, c)
            cell.border = BDR
            if row_fill:
                cell.fill = row_fill
        r7 += 1
    ws7.freeze_panes = "A5"
    ws7.auto_filter.ref = f"A4:G{max(r7 - 1, 4)}"
    _widths(ws7, [22, 14, 14, 11, 11, 26, 26])
    _setup_print(ws7, landscape=True)

    # ================= TAB 3: FA TABLE A3 LOT-WISE =================
    h3 = [
        "Lot ID", "Acq Date", "Status", "Plan Bucket", "Units",
        f"Unit Price ({ccy})", f"Cost BV ({ccy})", "SBI Acq Date", "SBI Acq Rate", "Initial (₹)",
        "Peak Date", f"Peak High ({ccy})", "Peak SBI Rate", "Peak (₹)",
        f"Closing ({ccy})", "Closing (₹)", f"Div ({ccy})", "Div (₹)",
        f"Sale ({ccy})", "Sale (₹)", "Sale SBI Rate", "Notes",
    ]
    _banner(
        ws3,
        f"Schedule FA Table A3 — Complete Lot-wise Audit ({len(comp.a3_lots)} FIFO Lots)",
        "Live Excel formulas calculate Initial = ROUND(BV×SBI, 2), Peak = MAX(Initial, ROUND(Units×High×SBI, 2)). Green = HELD on 31-Dec.",
        len(h3),
    )
    ws3.append([])
    # Row 3 holds reference Closing SBI rate so formulas stay dynamic!
    close_sbi_val = float(
        comp.sbi_used.get(f"{ccy}:{comp.rules.cy_end.isoformat()}").tt_buy
        if f"{ccy}:{comp.rules.cy_end.isoformat()}" in comp.sbi_used
        else 0
    )
    ws3.cell(3, 14, "31-Dec SBI TTBR:").font = F_BOLD
    ws3.cell(3, 15, close_sbi_val).number_format = INR2
    ws3.cell(3, 15).fill = FILL_INPUT
    ws3.cell(3, 15).font = F_INPUT
    for c, htxt in enumerate(h3, 1):
        ws3.cell(4, c, htxt)
    _style_hdr_row(ws3, 4, len(h3), FILL_NAVY, height=30)
    for c in (10, 14, 16, 18, 20):
        ws3.cell(4, c).fill = FILL_SLATE

    r3 = 5
    for x in comp.a3_lots:
        sale_sbi = (
            comp.sbi_used[f"{ccy}:{comp.rules.cy_end.isoformat()}"].tt_buy
            if x.status == "HELD"
            else (x.sale_inr / x.sale_ccy if x.sale_ccy > 0 else Decimal("0"))
        )
        # Look up exact settlement SBI rate from a3 sale lot date if available
        if x.status == "SOLD" and x.sale_ccy > 0:
            sale_sbi = (x.sale_inr / x.sale_ccy).quantize(Decimal("0.01"))
        vals = [
            x.lot_id, x.acq_date, x.status, x.plan_bucket, float(x.units),
            float(x.unit_price_ccy), float(x.cost_bv_ccy), x.sbi_acq_date, float(x.sbi_acq_rate),
            f"=ROUND(G{r3}*I{r3},2)",
            x.peak_date, float(x.peak_high_ccy), float(x.peak_sbi_rate),
            f"=MAX(J{r3},ROUND(E{r3}*L{r3}*M{r3},2))",
            float(x.closing_ccy),
            f"=ROUND(O{r3}*$O$3,2)" if x.status == "HELD" else 0,
            float(x.div_ccy), float(x.div_inr),
            float(x.sale_ccy),
            float(x.sale_inr) if x.status == "SOLD" else 0,
            float(sale_sbi) if x.status == "SOLD" else 0,
            x.note,
        ]
        for c, v in enumerate(vals, 1):
            cell = ws3.cell(r3, c, v)
            cell.font = F_TXT
            cell.border = BDR
            if x.status == "HELD":
                cell.fill = FILL_HELD
            elif r3 % 2 == 0:
                cell.fill = FILL_ALT
        ws3.cell(r3, 2).number_format = DT_FMT
        ws3.cell(r3, 8).number_format = DT_FMT
        ws3.cell(r3, 11).number_format = DT_FMT
        ws3.cell(r3, 5).number_format = U6
        for c in (6, 7, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21):
            ws3.cell(r3, c).number_format = INR2
        r3 += 1
    e3 = max(r3 - 1, 5)
    ws3.cell(r3, 1, f"TOTAL ({len(comp.a3_lots)} lots)")
    ws3.cell(r3, 5, f"=SUM(E5:E{e3})").number_format = U6
    for col_idx, col_ltr in [(7, "G"), (10, "J"), (14, "N"), (15, "O"), (16, "P"), (17, "Q"), (18, "R"), (19, "S"), (20, "T")]:
        ws3.cell(r3, col_idx, f"=SUM({col_ltr}5:{col_ltr}{e3})").number_format = INR2
    _style_tot_row(ws3, r3, len(h3))
    r3_tot = r3
    ws3.freeze_panes = "E5"
    ws3.auto_filter.ref = f"A4:V{e3}"
    _widths(ws3, [9, 12, 8, 15, 12, 11, 11, 12, 10, 13, 12, 11, 10, 13, 12, 13, 10, 11, 12, 13, 10, 30])
    _setup_print(ws3, landscape=True)

    # ================= TAB 2: FA TABLE A3 UTILITY (19 cols: A:K Winman + L:S Ref) =================
    _banner(
        ws2,
        f"ITR-3 Utility — Schedule FA Table A3 ({len(comp.a3_grouped)} Rows, LIVE SUMIFS from Tab 3)",
        "Cols A:K paste straight into Winman / ITR-3 Utility (whole rupees). Cols L:S are Reference Only (exact 2dp totals). Green = HELD; Amber = Winman Peak ≥ Sale floor.",
        19,
    )
    # Row 3 group headers
    ws2.merge_cells("A3:K3")
    g_a = ws2.cell(3, 1, "EXACT ITR-3 / WINMAN UTILITY COLUMNS (COPY A5:K" + str(4 + len(comp.a3_grouped)) + ")")
    g_a.fill = FILL_NAVY; g_a.font = F_HDR; g_a.alignment = Alignment(horizontal="center", vertical="center")
    ws2.merge_cells("L3:S3")
    g_b = ws2.cell(3, 12, "REFERENCE ONLY — LIVE SUMIFS FROM '3_FA_A3_Lotwise'")
    g_b.fill = FILL_TEAL; g_b.font = F_HDR; g_b.alignment = Alignment(horizontal="center", vertical="center")
    ws2.row_dimensions[3].height = 20

    h2 = [
        "Country Name", "Name", "Address (ASCII)", "Zip code", "Nature",
        "Date of\nacquiring interest", "Initial value\n(Rs.)", "Peak value\n(Rs.)",
        "Closing value\n(Rs.)", "Gross Income\nreceived", "Proceeds from\nSale/Redemption",
        "Status", "Units", "Exact Init (₹)", "Exact Peak (₹)",
        "Exact Close (₹)", "Exact Div (₹)", "Exact Sale (₹)", "Plans / Peak Date",
    ]
    for c, htxt in enumerate(h2, 1):
        ws2.cell(4, c, htxt)
    _style_hdr_row(ws2, 4, 19, FILL_NAVY, height=28)
    for c in range(12, 20):
        ws2.cell(4, c).fill = FILL_TEAL

    r2_i = 5
    for g in comp.a3_grouped:
        floored = cf.use_exact_peak_floor_sale and g.status == "SOLD" and g.peak_inr_winman > g.peak_inr
        ws2.cell(r2_i, 1, ent.issuer_country)
        ws2.cell(r2_i, 2, ent.issuer_name)
        ws2.cell(r2_i, 3, ent.issuer_address)
        ws2.cell(r2_i, 4, ent.issuer_zip)
        ws2.cell(r2_i, 5, ent.issuer_nature)
        ws2.cell(r2_i, 6, g.acq_date).number_format = DT_FMT
        ws2.cell(r2_i, 7, f"=ROUND(N{r2_i},0)").number_format = INR0
        if cf.use_exact_peak_floor_sale and g.status == "SOLD":
            ws2.cell(r2_i, 8, f"=ROUND(MAX(O{r2_i},R{r2_i}),0)").number_format = INR0
        else:
            ws2.cell(r2_i, 8, f"=ROUND(O{r2_i},0)").number_format = INR0
        ws2.cell(r2_i, 9, f"=ROUND(P{r2_i},0)").number_format = INR0
        ws2.cell(r2_i, 10, f"=ROUND(Q{r2_i},0)").number_format = INR0
        ws2.cell(r2_i, 11, f"=ROUND(R{r2_i},0)").number_format = INR0
        ws2.cell(r2_i, 12, g.status).alignment = Alignment(horizontal="center")
        ws2.cell(r2_i, 13, f"=SUMIFS('3_FA_A3_Lotwise'!$E$5:$E${e3},'3_FA_A3_Lotwise'!$B$5:$B${e3},F{r2_i},'3_FA_A3_Lotwise'!$C$5:$C${e3},L{r2_i})").number_format = U6
        for idx_c, src_col in [(14, "J"), (15, "N"), (16, "P"), (17, "R"), (18, "T")]:
            ws2.cell(r2_i, idx_c, f"=SUMIFS('3_FA_A3_Lotwise'!${src_col}$5:${src_col}${e3},'3_FA_A3_Lotwise'!$B$5:$B${e3},F{r2_i},'3_FA_A3_Lotwise'!$C$5:$C${e3},L{r2_i})").number_format = INR2
        ws2.cell(r2_i, 19, f"{', '.join(g.plans)} | Peak {g.peak_date.strftime('%d-%b-%y')}")
        rfill = FILL_WARN if floored else (FILL_HELD if g.status == "HELD" else (FILL_ALT if r2_i % 2 == 0 else None))
        for c in range(1, 20):
            cell = ws2.cell(r2_i, c)
            cell.font = F_TXT
            cell.border = BDR
            if rfill:
                cell.fill = rfill
        r2_i += 1
    e2 = max(r2_i - 1, 5)
    ws2.cell(r2_i, 1, f"TOTAL ({len(comp.a3_grouped)} rows)")
    for c_idx, ltr, nf in [
        (7, "G", INR0), (8, "H", INR0), (9, "I", INR0), (10, "J", INR0), (11, "K", INR0),
        (13, "M", U6), (14, "N", INR2), (15, "O", INR2), (16, "P", INR2), (17, "Q", INR2), (18, "R", INR2),
    ]:
        ws2.cell(r2_i, c_idx, f"=SUM({ltr}5:{ltr}{e2})").number_format = nf
    _style_tot_row(ws2, r2_i, 19)
    r2_tot = r2_i
    ws2.freeze_panes = "G5"
    ws2.auto_filter.ref = f"A4:S{e2}"
    _widths(ws2, [11, 13, 36, 9, 12, 14, 13, 13, 13, 12, 15, 8, 12, 13, 13, 13, 12, 13, 28])
    _setup_print(ws2, landscape=True)

    # ================= TAB 4: TABLE A2 CUSTODIAL ACCOUNT =================
    _banner(
        ws4,
        f"Schedule FA Table A2 — Foreign Custodial Account ({ent.custodian_name})",
        f"Country: {ent.custodian_country} | Account: {ent.account_number} | Opened: {ent.account_open_date.strftime('%d-%b-%Y')} | Live running cash ledger.",
        12,
    )
    ws4.merge_cells("A4:L4")
    s4a = ws4.cell(4, 1, "EXACT 2-ROW WINMAN / ITR-3 ENTRY BLOCK (COPY A6:L7)")
    s4a.fill = FILL_SLATE; s4a.font = F_HDR; s4a.alignment = Alignment(horizontal="center")
    h4_top = ["Country", "Institution Name", "Address", "Zip", "Account Type", "Account No.", "Ownership", "Open Date", "Peak (₹)", "Closing (₹)", "Gross Income (₹)", "Nature of Income"]
    for c, htxt in enumerate(h4_top, 1):
        ws4.cell(5, c, htxt)
    _style_hdr_row(ws4, 5, 12, FILL_NAVY)

    base_a2 = [ent.custodian_country, ent.custodian_name, ent.custodian_address, ent.custodian_zip, ent.account_type, ent.account_number, ent.ownership, ent.account_open_date]
    for c, v in enumerate(base_a2, 1):
        ws4.cell(6, c, v)
        ws4.cell(7, c, v)
    ws4.cell(6, 8).number_format = DT_FMT
    ws4.cell(7, 8).number_format = DT_FMT
    ws4.cell(6, 9, round(_d(comp.a2.peak_cash_incl_wire_inr))).number_format = INR0
    ws4.cell(6, 10, round(_d(comp.a2.closing_cash_inr))).number_format = INR0
    ws4.cell(6, 11, round(_d(comp.a2.cy_gross_div_inr))).number_format = INR0
    ws4.cell(6, 12, "Dividend")
    ws4.cell(7, 9, 0).number_format = INR0
    ws4.cell(7, 10, 0).number_format = INR0
    ws4.cell(7, 11, round(_d(comp.a2.cy_sale_proceeds_inr))).number_format = INR0
    ws4.cell(7, 12, "Proceeds from sale/redemption")
    for rr in (6, 7):
        for c in range(1, 13):
            ws4.cell(rr, c).border = BDR
            ws4.cell(rr, c).fill = FILL_HELD if rr == 6 else FILL_ALT
            ws4.cell(rr, c).font = F_BOLD if c in (9, 10, 11) else F_TXT

    # KPI Summary Strip (rows 9-10)
    kpis4 = [
        ("Opening Cash", comp.a2.opening_cash_ccy, comp.a2.opening_cash_inr, comp.rules.cy_start),
        ("Peak Incl. Wire", comp.a2.peak_cash_incl_wire_ccy, comp.a2.peak_cash_incl_wire_inr, comp.a2.peak_cash_incl_wire_date),
        ("Peak Excl. Wire", comp.a2.peak_cash_excl_wire_ccy, comp.a2.peak_cash_excl_wire_inr, comp.a2.peak_cash_excl_wire_date),
        ("Closing Cash", comp.a2.closing_cash_ccy, comp.a2.closing_cash_inr, comp.rules.cy_end),
    ]
    ws4.cell(9, 1, "CASH SUMMARY").font = F_SEC
    for idx, (lbl, c_amt, i_amt, d_val) in enumerate(kpis4):
        col = 1 + idx * 3
        ws4.merge_cells(start_row=9, start_column=col, end_row=9, end_column=col + 2)
        c_lbl = ws4.cell(9, col, f"{lbl} ({d_val.strftime('%d-%b-%Y')})")
        c_lbl.fill = FILL_TEAL; c_lbl.font = F_HDR; c_lbl.alignment = Alignment(horizontal="center")
        ws4.cell(10, col, f"{ccy} {c_amt:,.2f}").font = F_BOLD
        ws4.cell(10, col + 1, float(i_amt)).number_format = INR2
        ws4.cell(10, col + 1).font = F_BOLD
        ws4.cell(10, col + 2, "INR").alignment = Alignment(horizontal="center")
        for cc in range(col, col + 3):
            ws4.cell(10, cc).fill = FILL_INPUT
            ws4.cell(10, cc).border = BDR

    # Running Cash Ledger starting row 13
    ws4.cell(12, 1, f"COMPLETE CY {comp.rules.cy_start.year} CUSTODIAL CASH LEDGER").font = F_SEC
    h4_led = ["Date", "Flow Type", "Description", f"Cash Flow ({ccy})", f"Running ({ccy})", "SBI TTBR", "Running (₹)"]
    for c, htxt in enumerate(h4_led, 1):
        ws4.cell(13, c, htxt)
    _style_hdr_row(ws4, 13, 7, FILL_NAVY)
    r4 = 14
    for idx_ev, ev in enumerate(comp.a2.events):
        ws4.cell(r4, 1, ev.tx_date).number_format = DT_FMT
        ws4.cell(r4, 2, ev.flow_type).alignment = Alignment(horizontal="center")
        ws4.cell(r4, 3, ev.description)
        ws4.cell(r4, 4, float(ev.cash_flow_ccy)).number_format = INR2
        ws4.cell(r4, 5, f"=D{r4}" if idx_ev == 0 else f"=ROUND(E{r4-1}+D{r4},2)").number_format = INR2
        ws4.cell(r4, 6, float(ev.sbi_rate)).number_format = INR2
        ws4.cell(r4, 7, f"=ROUND(E{r4}*F{r4},2)").number_format = INR2
        rf = FILL_WARN if ev.flow_type == "SALE" else (FILL_HELD if idx_ev == len(comp.a2.events) - 1 else (FILL_ALT if r4 % 2 == 0 else None))
        for c in range(1, 8):
            ws4.cell(r4, c).border = BDR
            ws4.cell(r4, c).font = F_TXT
            if rf:
                ws4.cell(r4, c).fill = rf
        r4 += 1
    ws4.freeze_panes = "A14"
    _widths(ws4, [13, 18, 36, 13, 14, 13, 15, 13, 13, 13, 14, 24])
    _setup_print(ws4, landscape=True)

    # ================= TAB 5: SCHEDULE CG (RULE 115) =================
    _banner(
        ws5,
        f"Schedule CG — Capital Gains (FY {comp.rules.fy_start.year}–{str(comp.rules.fy_end.year)[-2:]}, Rule 115 Preceding Month-End SBI TTBR)",
        "Foreign shares: strictly > 24 calendar months = LTCG (s. 112(1)(a) 12.5% without indexation). Yellow = 729–731 day boundary lot (verify vs Winman popup!).",
        17,
    )
    # Summary Box rows 4-7 (live COUNTIF / SUMIF!)
    sum_hdrs = ["Class", "Lots", "Tax Treatment", "FVC (₹)", "Cost BV (₹)", "Net Gain (₹)", "Base Tax Est. (₹)"]
    for c, htxt in enumerate(sum_hdrs, 1):
        ws5.cell(4, c, htxt)
    _style_hdr_row(ws5, 4, 7, FILL_TEAL)

    e5_est = max(10 + len(comp.cg_lots), 11)
    ws5.cell(5, 1, "LTCG").font = F_BOLD
    ws5.cell(5, 2, f'=COUNTIF(F11:F{e5_est},"LTCG")').number_format = INR0
    ws5.cell(5, 3, "s. 112(1)(a) — 12.5% (no index., no ₹1.25L)")
    ws5.cell(5, 4, f'=SUMIF(F11:F{e5_est},"LTCG",O11:O{e5_est})').number_format = INR2
    ws5.cell(5, 5, f'=SUMIF(F11:F{e5_est},"LTCG",K11:K{e5_est})').number_format = INR2
    ws5.cell(5, 6, "=D5-E5").number_format = INR2
    ws5.cell(5, 7, "=ROUND(MAX(0,F5)*0.125,0)").number_format = INR0
    for c in range(1, 8):
        ws5.cell(5, c).fill = FILL_HELD; ws5.cell(5, c).border = BDR

    ws5.cell(6, 1, "STCG").font = F_BOLD
    ws5.cell(6, 2, f'=COUNTIF(F11:F{e5_est},"STCG")').number_format = INR0
    ws5.cell(6, 3, "Slab Rate (NOT s. 111A 20%)")
    ws5.cell(6, 4, f'=SUMIF(F11:F{e5_est},"STCG",O11:O{e5_est})').number_format = INR2
    ws5.cell(6, 5, f'=SUMIF(F11:F{e5_est},"STCG",K11:K{e5_est})').number_format = INR2
    ws5.cell(6, 6, "=D6-E6").number_format = INR2
    ws5.cell(6, 7, "Per Slab")
    for c in range(1, 8):
        ws5.cell(6, c).fill = FILL_WARN; ws5.cell(6, c).border = BDR

    ws5.cell(7, 1, "TOTAL")
    ws5.cell(7, 2, "=SUM(B5:B6)").number_format = INR0
    ws5.cell(7, 3, "Exact Schedule CG Totals (Rule 115)")
    ws5.cell(7, 4, "=SUM(D5:D6)").number_format = INR2
    ws5.cell(7, 5, "=SUM(E5:E6)").number_format = INR2
    ws5.cell(7, 6, "=SUM(F5:F6)").number_format = INR2
    ws5.cell(7, 7, "=G5").number_format = INR0
    _style_tot_row(ws5, 7, 7)

    ws5.cell(9, 1, f"LOT-WISE CAPITAL GAINS ({len(comp.cg_lots)} SOLD LOTS)").font = F_SEC
    h5 = [
        "Lot ID", "Acq Date", "Sale Date", "Plan Bucket", "Days", "Class",
        "Units", f"Cost ({ccy})", "R115 Acq Date", "R115 Acq Rate", "Cost (₹)",
        f"Sale ({ccy})", "R115 Sale Date", "R115 Sale Rate", "FVC (₹)", "Gain (₹)", "Adv Tax Bucket",
    ]
    for c, htxt in enumerate(h5, 1):
        ws5.cell(10, c, htxt)
    _style_hdr_row(ws5, 10, 17, FILL_NAVY)

    r5 = 11
    for x in comp.cg_lots:
        vals = [
            x.lot_id, x.acq_date, x.sale_date, x.plan_bucket, x.holding_days, x.classification,
            float(x.units), float(x.cost_bv_ccy), x.r115_acq_date, float(x.r115_acq_rate),
            f"=ROUND(H{r5}*J{r5},2)",
            float(x.sale_ccy), x.r115_sale_date, float(x.r115_sale_rate),
            f"=ROUND(L{r5}*N{r5},2)",
            f"=O{r5}-K{r5}", x.bucket,
        ]
        rf = FILL_WARN if x.holding_days in (729, 730, 731) else (FILL_HELD if x.classification == "LTCG" else (FILL_ALT if r5 % 2 == 0 else None))
        for c, v in enumerate(vals, 1):
            cell = ws5.cell(r5, c, v)
            cell.border = BDR; cell.font = F_TXT
            if rf:
                cell.fill = rf
        ws5.cell(r5, 2).number_format = DT_FMT
        ws5.cell(r5, 3).number_format = DT_FMT
        ws5.cell(r5, 9).number_format = DT_FMT
        ws5.cell(r5, 13).number_format = DT_FMT
        ws5.cell(r5, 7).number_format = U6
        for c in (8, 10, 11, 12, 14, 15, 16):
            ws5.cell(r5, c).number_format = INR2
        r5 += 1
    e5 = max(r5 - 1, 11)
    if comp.cg_lots:
        ws5.cell(r5, 1, "TOTAL")
        ws5.cell(r5, 7, f"=SUM(G11:G{e5})").number_format = U6
        for ci, ltr in [(8, "H"), (11, "K"), (12, "L"), (15, "O"), (16, "P")]:
            ws5.cell(r5, ci, f"=SUM({ltr}11:{ltr}{e5})").number_format = INR2
        _style_tot_row(ws5, r5, 17)
    ws5.freeze_panes = "A11"
    ws5.auto_filter.ref = f"A10:Q{e5}"
    _widths(ws5, [9, 12, 12, 15, 7, 8, 12, 12, 13, 10, 13, 12, 13, 10, 13, 13, 22])
    _setup_print(ws5, landscape=True)

    # ================= TAB 6: DIVIDENDS / OS / FSI / FORM 67 =================
    _banner(
        ws6,
        "Dividends — CY Schedule FA vs. FY Schedule OS Point 10(i), FSI, TR & Form 67 (Rule 128(5))",
        "Blue cell holds Avg Tax Rate % — change it anytime to recalculate live FTC relief!",
        14,
    )
    h6 = [
        "Pay Date", "Ex-Div Date", f"Gross ({ccy})", f"WHT ({ccy})", f"Net ({ccy})",
        "Exact SBI", "FA Gross (₹)", "R115 Date", "R115 Rate", "OS Gross (₹)",
        "OS WHT (₹)", "In CY FA", "In FY OS", "Adv Tax Bucket",
    ]
    for c, htxt in enumerate(h6, 1):
        ws6.cell(4, c, htxt)
    _style_hdr_row(ws6, 4, 14, FILL_NAVY)

    r6 = 5
    for d in comp.dividends_all:
        vals = [
            d.pay_date, d.ex_div_date, float(d.gross_ccy), float(d.wht_ccy), f"=C{r6}-D{r6}",
            float(d.exact_sbi_rate), f"=ROUND(C{r6}*F{r6},2)", d.r115_date, float(d.r115_rate),
            f"=ROUND(C{r6}*I{r6},2)", f"=ROUND(D{r6}*I{r6},2)",
            "YES" if d.in_cy_fa else "NO", "YES" if d.in_fy_os else "NO", d.os_bucket,
        ]
        rf = FILL_HELD if (d.in_cy_fa and d.in_fy_os) else (FILL_WARN if not d.in_cy_fa and not d.in_fy_os else None)
        for c, v in enumerate(vals, 1):
            cell = ws6.cell(r6, c, v)
            cell.border = BDR; cell.font = F_TXT
            if rf:
                cell.fill = rf
        ws6.cell(r6, 1).number_format = DT_FMT
        if d.ex_div_date:
            ws6.cell(r6, 2).number_format = DT_FMT
        ws6.cell(r6, 8).number_format = DT_FMT
        for c in (3, 4, 5, 6, 7, 9, 10, 11):
            ws6.cell(r6, c).number_format = INR2
        r6 += 1
    e6 = max(r6 - 1, 5)
    ws6.cell(r6, 1, "TOTAL FY OS")
    ws6.cell(r6, 3, f'=SUMIF(M5:M{e6},"YES",C5:C{e6})').number_format = INR2
    ws6.cell(r6, 4, f'=SUMIF(M5:M{e6},"YES",D5:D{e6})').number_format = INR2
    ws6.cell(r6, 7, f'=SUMIF(L5:L{e6},"YES",G5:G{e6})').number_format = INR2
    ws6.cell(r6, 10, f'=SUMIF(M5:M{e6},"YES",J5:J{e6})').number_format = INR2
    ws6.cell(r6, 11, f'=SUMIF(M5:M{e6},"YES",K5:K{e6})').number_format = INR2
    _style_tot_row(ws6, r6, 14)
    r6_tot = r6

    # Quarterly Advance-Tax Breakup (Point 10(i)) via SUMIFS
    q_start = r6 + 2
    ws6.cell(q_start, 1, "SCHEDULE OS POINT 10(i) — QUARTERLY ADVANCE-TAX BREAKUP (FY)").font = F_SEC
    for c, htxt in enumerate(["Period Bucket", "Gross Div (₹ exact)", "Enter Rounded (₹)", "Foreign WHT (₹)"], 1):
        ws6.cell(q_start + 1, c, htxt)
    _style_hdr_row(ws6, q_start + 1, 4, FILL_TEAL)
    qr = q_start + 2
    for bkt in fy_quarter_labels(comp.rules.fy_start):
        ws6.cell(qr, 1, bkt)
        ws6.cell(qr, 2, f'=SUMIFS(J5:J{e6},M5:M{e6},"YES",N5:N{e6},A{qr})').number_format = INR2
        ws6.cell(qr, 3, f"=ROUND(B{qr},0)").number_format = INR0
        ws6.cell(qr, 4, f'=SUMIFS(K5:K{e6},M5:M{e6},"YES",N5:N{e6},A{qr})').number_format = INR2
        for c in range(1, 5):
            ws6.cell(qr, c).border = BDR; ws6.cell(qr, c).font = F_TXT
        qr += 1
    ws6.cell(qr, 1, "TOTAL FY")
    ws6.cell(qr, 2, f"=SUM(B{q_start+2}:B{qr-1})").number_format = INR2
    ws6.cell(qr, 3, f"=SUM(C{q_start+2}:C{qr-1})").number_format = INR0
    ws6.cell(qr, 4, f"=SUM(D{q_start+2}:D{qr-1})").number_format = INR2
    _style_tot_row(ws6, qr, 4)

    # Rule 128(5) FTC Calculator Box (cols F..I beside quarterly table)
    ws6.cell(q_start, 6, "FORM 67 / RULE 128(5) FTC CALCULATOR").font = F_SEC
    for c, htxt in enumerate(["Metric", "Value", "Note"], 6):
        cell = ws6.cell(q_start + 1, c, htxt)
        cell.fill = FILL_SLATE
        cell.font = F_HDR
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        cell.border = BDR
    ftc_rows = [
        ("FY Dividend Income (₹)", f"=ROUND(J{r6_tot},0)", "Linked from Table above", INR0, False),
        ("Foreign WHT Paid (₹)", f"=ROUND(K{r6_tot},0)", "Canada 25% DTAA Art. 10 / WHT", INR0, False),
        ("Average Indian Tax Rate (%)", float(cf.average_tax_rate_pct or Decimal("0")), "EDIT THIS INPUT (Total Tax / Total Income)", "0.00\"%\"", True),
        ("Tax Payable in India (₹)", f"=ROUND(G{q_start+2}*(G{q_start+4}/100),0)", "Dividend × Avg Rate %", INR0, False),
        ("FTC Relief Allowed u/s 90 (₹)", f"=MIN(G{q_start+3},G{q_start+5})", "Lower of WHT or Indian Tax (Rule 128(5))", INR0, False),
    ]
    fr = q_start + 2
    for lbl, val, note, nf, is_inp in ftc_rows:
        ws6.cell(fr, 6, lbl).font = F_BOLD
        cv = ws6.cell(fr, 7, val)
        cv.number_format = nf
        cv.fill = FILL_INPUT if is_inp else (FILL_HELD if fr == q_start + 6 else None or PatternFill(fill_type=None))
        cv.font = F_INPUT if is_inp else F_BOLD
        ws6.cell(fr, 8, note).font = F_TXT
        for cc in (6, 7, 8):
            ws6.cell(fr, cc).border = BDR
        fr += 1
    ws6.freeze_panes = "A5"
    _widths(ws6, [13, 12, 11, 10, 10, 11, 13, 12, 10, 13, 12, 9, 9, 22])
    _setup_print(ws6, landscape=True)

    # ================= TAB 8: RECONCILIATION GATES =================
    _banner(
        ws8,
        "5 Hard Reconciliation Gates — Automated Integrity Verification",
        "All blocking gates MUST PASS before Winman copy, Excel/PDF exports, or Finalize & Lock.",
        8,
    )
    h8 = ["Code", "Reconciliation Check", "Status", "Blocking", "Expected", "Actual", "Difference", "Detail"]
    for c, htxt in enumerate(h8, 1):
        ws8.cell(4, c, htxt)
    _style_hdr_row(ws8, 4, 8, FILL_NAVY)
    r8 = 5
    for g in recon.gates:
        vals = [g.code, g.title, "PASS" if g.passed else "FAIL", "YES" if g.blocking else "NO", g.expected, g.actual, g.diff, g.detail]
        for c, v in enumerate(vals, 1):
            cell = ws8.cell(r8, c, v)
            cell.border = BDR; cell.font = F_BOLD if c in (1, 3) else F_TXT
        ws8.cell(r8, 3).fill = FILL_HELD if g.passed else FILL_RED
        ws8.cell(r8, 3).alignment = Alignment(horizontal="center")
        r8 += 1
    ws8.freeze_panes = "A5"
    _widths(ws8, [16, 44, 10, 10, 22, 22, 28, 46])
    _setup_print(ws8, landscape=True)

    # ================= TAB 9: PRIOR YEARS & FAST-DS 2026 =================
    _banner(
        ws9,
        "Prior-Year 31-Dec Snapshots & FAST-DS Scheme 2026 Valuation Check",
        "Historical snapshots computed automatically from multi-year statements. FAST-DS uses FBIL 30-Mar-2026 rate (FAQ Q.55) & extended deadline 31-Jan-2027.",
        10,
    )
    ws9.cell(4, 1, "PRIOR-YEAR 31-DEC HOLDINGS & CASH SNAPSHOTS (AUTO-COMPUTED)").font = F_SEC
    h9p = ["CY End (AY)", "Units Held", f"Cost BV ({ccy})", f"Close ({ccy})", f"Securities ({ccy})", f"Cash ({ccy})", f"Total ({ccy})", "SBI TTBR", "Total (₹)", "BMA ₹20L?"]
    for c, htxt in enumerate(h9p, 1):
        ws9.cell(5, c, htxt)
    _style_hdr_row(ws9, 5, 10, FILL_TEAL)
    r9 = 6
    if prior_snapshots:
        for ps in prior_snapshots:
            ws9.cell(r9, 1, f"{ps.as_of_date.strftime('%d-%b-%Y')} ({ps.ay_label})")
            ws9.cell(r9, 2, float(ps.units_held)).number_format = U6
            ws9.cell(r9, 3, float(ps.bv_ccy)).number_format = INR2
            ws9.cell(r9, 4, float(ps.close_price_ccy)).number_format = INR2
            ws9.cell(r9, 5, float(ps.securities_ccy)).number_format = INR2
            ws9.cell(r9, 6, float(ps.cash_ccy)).number_format = INR2
            ws9.cell(r9, 7, f"=E{r9}+F{r9}").number_format = INR2
            ws9.cell(r9, 8, float(ps.sbi_rate)).number_format = INR2
            ws9.cell(r9, 9, f"=ROUND(G{r9}*H{r9},2)").number_format = INR2
            ws9.cell(r9, 10, f'=IF(I{r9}<=2000000,"≤ ₹20L","EXCEEDS")').alignment = Alignment(horizontal="center")
            for c in range(1, 11):
                ws9.cell(r9, c).border = BDR
                ws9.cell(r9, c).fill = FILL_HELD if ps.total_inr <= Decimal("2000000") else FILL_WARN
                ws9.cell(r9, c).font = F_TXT
            r9 += 1
    else:
        ws9.cell(r9, 1, "No prior calendar-year history in this statement.").font = F_TXT
        r9 += 1

    f_start = r9 + 2
    ws9.cell(f_start, 1, "FAST-DS SCHEME 2026 SNAPSHOT (31-MAR-2026)").font = F_SEC
    for c, htxt in enumerate(["Field", "Value", "Statutory Note"], 1):
        ws9.cell(f_start + 1, c, htxt)
    _style_hdr_row(ws9, f_start + 1, 3, FILL_NAVY)
    fr9 = f_start + 2
    if fastds:
        items = [
            ("Valuation Date", fastds.valuation_date, DT_FMT, "31-Mar-2026 snapshot"),
            ("Filing Deadline", fastds.deadline, DT_FMT, fastds.deadline_note),
            (f"FBIL FX Rate (INR / {fastds.currency})", float(fastds.fx_rate_used), "0.0000", "CBDT Supplementary FAQ Q.55 (30-Mar-2026)"),
            ("Units Held", float(fastds.units_on_val_date), U6, "FIFO open lots on 31-Mar-2026"),
            (f"Market Price ({fastds.currency})", float(fastds.market_price_ccy), INR2, "Close on/before 31-Mar-2026"),
            (f"Market Value ({fastds.currency})", f"=ROUND(B{fr9+3}*B{fr9+4},2)", INR2, "Units × Close"),
            (f"Cash Balance ({fastds.currency})", float(fastds.cash_on_val_date_ccy), INR2, "Pending cash on 31-Mar-2026"),
            ("This Account Value (₹)", f"=ROUND((B{fr9+5}+B{fr9+6})*B{fr9+2},2)", INR2, "Total × FBIL FX rate"),
            ("Other Foreign Movable Assets (₹)", float(fastds.other_foreign_movable_assets_inr), INR2, "User-entered across other foreign accounts"),
            ("Aggregate Movable Assets (₹)", f"=B{fr9+7}+B{fr9+8}", INR2, "Tested against ₹20 Lakh BMA cap"),
            ("BMA ₹20L Movable Relief", f'=IF(B{fr9+9}<=2000000,"YES","NO")', "@", "Assets ONLY — never excuses undisclosed income!"),
            ("FAST-DS Category Hint", fastds.category_hint, "@", fastds.note),
        ]
        for lbl, val, nf, note in items:
            ws9.cell(fr9, 1, lbl).font = F_BOLD
            cv = ws9.cell(fr9, 2, val)
            cv.number_format = nf
            cv.font = F_BOLD
            ws9.cell(fr9, 3, note).font = F_TXT
            for c in range(1, 4):
                ws9.cell(fr9, c).border = BDR
                if lbl == "BMA ₹20L Movable Relief":
                    ws9.cell(fr9, c).fill = FILL_HELD if fastds.bma_20l_relief_applies else FILL_RED
            fr9 += 1
    else:
        ws9.cell(fr9, 1, "Not applicable for this Assessment Year").font = F_TXT
    _widths(ws9, [30, 22, 16, 13, 15, 13, 14, 11, 16, 13])
    _setup_print(ws9, landscape=True)

    # ================= TAB 1: AUDIT REPORT & GUIDE (LIVE CROSS-SHEET LINKS) =================
    _banner(
        ws1,
        f"ForeignAssetDesk — Audit Pack & Executive Summary | {cf.client_label} (AY {cf.assessment_year})",
        f"WP Ref: {cf.wp_ref or 'N/A'} | Status: {cf.status.value} v{cf.version} | Governing Law: {cf.governing_act} | Prepared: {cf.prepared_by or '—'} | Reviewed: {cf.reviewed_by or '—'}",
        6,
    )
    ws1.cell(4, 1, "1. ENTITY & CUSTODIAN MASTER").font = F_SEC
    for c, htxt in enumerate(["Field", "Verified Value", "Tab / Rule Reference"], 1):
        ws1.cell(5, c, htxt)
    _style_hdr_row(ws1, 5, 3, FILL_SLATE)
    meta_rows = [
        ("Client / Residential Status", f"{cf.client_label} ({cf.client_id}) — {cf.residential_status}", "4th Proviso to s. 139(1)"),
        ("Issuer (Table A3)", f"{ent.issuer_name} ({ent.issuer_country}) — {ent.exchange}: {ent.ticker}", "Tab 2 & Tab 3"),
        ("Custodian (Table A2)", f"{ent.custodian_name} ({ent.custodian_country}) — A/c {ent.account_number}", "Tab 4"),
        ("Statement Currency", f"{ccy} (never inferred from country!)", "All tabs"),
        ("All 5 Reconciliation Gates", "PASS — FILING READY" if recon.all_passed else "FAIL — DO NOT FILE", "Tab 8"),
    ]
    rm = 6
    for k, v, ref in meta_rows:
        ws1.cell(rm, 1, k).font = F_BOLD
        cv = ws1.cell(rm, 2, v)
        if k == "All 5 Reconciliation Gates":
            cv.fill = FILL_HELD if recon.all_passed else FILL_RED
            cv.font = F_BOLD
        ws1.cell(rm, 3, ref).font = F_TXT
        for c in range(1, 4):
            ws1.cell(rm, c).border = BDR
        rm += 1

    ws1.cell(12, 1, "2. LIVE EXECUTIVE SUMMARY (LINKED VIA FORMULAS TO TABS 2–6)").font = F_SEC
    for c, htxt in enumerate(["Schedule / Metric", "Exact Value (₹)", "Winman Rounded (₹)", "Source Tab"], 1):
        ws1.cell(13, c, htxt)
    _style_hdr_row(ws1, 13, 4, FILL_NAVY)
    exec_rows = [
        ("Table A3 — Initial Value", f"='2_FA_A3_ByDate_UTILITY'!N{r2_tot}", f"='2_FA_A3_ByDate_UTILITY'!G{r2_tot}", "Tab 2"),
        ("Table A3 — Peak Value (Winman Floor)", f"='2_FA_A3_ByDate_UTILITY'!O{r2_tot}", f"='2_FA_A3_ByDate_UTILITY'!H{r2_tot}", "Tab 2"),
        ("Table A3 — Closing Value", f"='2_FA_A3_ByDate_UTILITY'!P{r2_tot}", f"='2_FA_A3_ByDate_UTILITY'!I{r2_tot}", "Tab 2"),
        ("Table A3 — Gross Dividend (CY)", f"='2_FA_A3_ByDate_UTILITY'!Q{r2_tot}", f"='2_FA_A3_ByDate_UTILITY'!J{r2_tot}", "Tab 2"),
        ("Table A3 — Sale Proceeds (CY)", f"='2_FA_A3_ByDate_UTILITY'!R{r2_tot}", f"='2_FA_A3_ByDate_UTILITY'!K{r2_tot}", "Tab 2"),
        ("Table A2 — Closing Cash (CY)", "='4_FA_A2_Custodial_Account'!K6", "='4_FA_A2_Custodial_Account'!J6", "Tab 4"),
        ("Schedule CG — LTCG Gain (Rule 115)", "='5_CG_Rule115'!F5", "=ROUND('5_CG_Rule115'!F5,0)", "Tab 5"),
        ("Schedule CG — STCG Gain (Rule 115)", "='5_CG_Rule115'!F6", "=ROUND('5_CG_Rule115'!F6,0)", "Tab 5"),
        ("Schedule CG — Total Capital Gain", "='5_CG_Rule115'!F7", "=ROUND('5_CG_Rule115'!F7,0)", "Tab 5"),
        ("Cross-Schedule FX Diff (A3 Sale − CG FVC)", f"='2_FA_A3_ByDate_UTILITY'!R{r2_tot}-'5_CG_Rule115'!D7", f"=ROUND('2_FA_A3_ByDate_UTILITY'!R{r2_tot}-'5_CG_Rule115'!D7,0)", "Tab 2 vs Tab 5"),
        ("Schedule OS — FY Gross Dividend (Rule 115)", f"='6_Dividends_OS_FSI_TR_Form67'!J{r6_tot}", f"=ROUND('6_Dividends_OS_FSI_TR_Form67'!J{r6_tot},0)", "Tab 6"),
        ("Form 67 — Foreign WHT Paid (FY)", f"='6_Dividends_OS_FSI_TR_Form67'!K{r6_tot}", f"=ROUND('6_Dividends_OS_FSI_TR_Form67'!K{r6_tot},0)", "Tab 6"),
        ("Form 67 — FTC Relief Allowed (Rule 128(5))", f"='6_Dividends_OS_FSI_TR_Form67'!G{q_start+6}", f"='6_Dividends_OS_FSI_TR_Form67'!G{q_start+6}", "Tab 6"),
    ]
    re_r = 14
    for lbl, f_ex, f_rd, src in exec_rows:
        ws1.cell(re_r, 1, lbl).font = F_BOLD
        ws1.cell(re_r, 2, f_ex).number_format = INR2
        ws1.cell(re_r, 3, f_rd).number_format = INR0
        ws1.cell(re_r, 4, src).alignment = Alignment(horizontal="center")
        for c in range(1, 5):
            ws1.cell(re_r, c).border = BDR
            if re_r % 2 == 0:
                ws1.cell(re_r, c).fill = FILL_ALT
        re_r += 1
    ws1.cell(19, 2, "='4_FA_A2_Custodial_Account'!J6").number_format = INR0  # Closing cash exact ref fix

    ws1.cell(re_r + 1, 1, "3. TAB DIRECTORY").font = F_SEC
    ws1.cell(re_r + 2, 1, "Tab 2: Paste Cols A:K directly into Winman Table A3 | Tab 3: Full FIFO audit | Tab 4: Table A2 2-row block + Cash Ledger | Tab 5: Schedule CG (Rule 115) | Tab 6: OS Point 10(i) + FTC Calculator | Tab 7: SBI PDF links | Tab 8: 5 Gates | Tab 9: Prior Yrs & FAST-DS 2026.").font = F_TXT
    ws1.merge_cells(start_row=re_r + 2, start_column=1, end_row=re_r + 2, end_column=6)
    ws1.row_dimensions[re_r + 2].height = 30
    ws1.cell(re_r + 2, 1).alignment = Alignment(wrap_text=True, vertical="center")
    _widths(ws1, [42, 34, 22, 14, 10, 10])
    _setup_print(ws1, landscape=False)

    wb.save(out_path)
    return out_path
