"""Printable A4 Audit Working Paper HTML + Headless Chrome PDF Exporter.

Honors all BrandingSettings toggles:
- show_ca_branding: OFF = clean neutral header; ON = full CA letterhead
- practice_type: PROPRIETORSHIP vs FIRM_LLP
- auto_wp_ref: optional WP reference code
- show_udin_line: optional UDIN sign-off line
"""
from __future__ import annotations

import html
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Optional

from core.fastds_engine import FASTDSValuationResult
from core.itr3_engine import ITR3Computation
from core.ledger import r0
from core.reconcile import ReconciliationReport
from core.schema import BrandingSettings, CaseFile, PracticeType


def _e(v: object) -> str:
    return html.escape("" if v is None else str(v))


def _inr(v: Decimal | None, decimals: int = 2) -> str:
    if v is None:
        return "—"
    if decimals == 0:
        return f"₹{int(r0(v)):,}"
    return f"₹{v:,.2f}"


def _find_browser() -> Optional[str]:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for p in candidates:
        if Path(p).exists():
            return p
    for name in ("chrome", "chromium", "msedge", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _render_branding_header(branding: BrandingSettings, cf: CaseFile) -> str:
    wp = f'<span class="wp-tag">WP Ref: {_e(cf.wp_ref)}</span>' if (branding.auto_wp_ref and cf.wp_ref) else ""
    if not branding.show_ca_branding:
        return f"""
        <div class="letterhead neutral">
          <div>
            <div class="lh-title">Foreign Assets &amp; Overseas Income — Audit Working Paper</div>
            <div class="lh-sub">Assessment Year {_e(cf.assessment_year)} &nbsp;|&nbsp; {_e(cf.governing_act)}</div>
          </div>
          <div class="lh-right">{wp}<div class="status-pill {_e(cf.status.value.lower())}">{_e(cf.status.value)} v{cf.version}</div></div>
        </div>
        """
    if branding.practice_type == PracticeType.PROPRIETORSHIP:
        name = branding.proprietor_name or branding.firm_name or "Chartered Accountant"
        creds = f"Chartered Accountant (Proprietor) &nbsp;|&nbsp; M. No. {_e(branding.membership_no)}" if branding.membership_no else "Chartered Accountant (Proprietor)"
    else:
        name = branding.firm_name or "Chartered Accountants"
        frn_part = f"FRN: {_e(branding.frn)}" if branding.frn else ""
        partners = f" &nbsp;|&nbsp; Partners: {_e(', '.join(branding.partner_names))}" if branding.partner_names else ""
        creds = f"Chartered Accountants {(' | ' + frn_part) if frn_part else ''}{partners}"
    addr = f'<div class="lh-addr">{_e(branding.address)}</div>' if branding.address else ""
    return f"""
    <div class="letterhead branded">
      <div>
        <div class="lh-firm">{_e(name)}</div>
        <div class="lh-creds">{creds}</div>
        {addr}
      </div>
      <div class="lh-right">{wp}<div class="status-pill {_e(cf.status.value.lower())}">{_e(cf.status.value)} v{cf.version}</div></div>
    </div>
    """


def render_audit_html(
    cf: CaseFile,
    comp: ITR3Computation,
    recon: ReconciliationReport,
    fastds: Optional[FASTDSValuationResult],
    branding: BrandingSettings,
) -> str:
    ent = cf.data.entity
    ccy = ent.quote_currency.value
    fx_bridge = comp.a3_sale_inr - (comp.ltcg_fvc_inr + comp.stcg_fvc_inr)
    peak_winman_sum = sum((g.peak_inr_winman for g in comp.a3_grouped), Decimal("0"))
    peak_winman_r0 = sum((r0(g.peak_inr_winman) for g in comp.a3_grouped), Decimal("0"))

    gate_rows = "".join(
        f"""<tr>
          <td><strong>{_e(g.code)}</strong></td>
          <td>{_e(g.title)}</td>
          <td><span class="badge {'pass' if g.passed else 'fail'}">{'PASS' if g.passed else 'FAIL'}</span></td>
          <td class="num">{_e(g.expected)}</td>
          <td class="num">{_e(g.actual)}</td>
          <td>{_e(g.diff)}</td>
        </tr>"""
        for g in recon.gates
    )

    a3_rows = "".join(
        f"""<tr>
          <td>{_e(g.acq_date.strftime('%d-%b-%Y'))}</td>
          <td>{_e(g.status)}</td>
          <td class="num">{g.units:.6f}</td>
          <td class="num">{int(r0(g.init_inr)):,}</td>
          <td class="num">{int(r0(g.peak_inr_winman if cf.use_exact_peak_floor_sale else g.peak_inr)):,}</td>
          <td class="num">{int(r0(g.closing_inr)):,}</td>
          <td class="num">{int(r0(g.div_inr)):,}</td>
          <td class="num">{int(r0(g.sale_inr)):,}</td>
        </tr>"""
        for g in comp.a3_grouped
    )

    div_rows = "".join(
        f"""<tr>
          <td>{_e(d.pay_date.strftime('%d-%b-%Y'))}</td>
          <td>{_e(d.ex_div_date.strftime('%d-%b-%Y') if d.ex_div_date else '—')}</td>
          <td class="num">{d.gross_ccy:.2f}</td>
          <td class="num">{d.wht_ccy:.2f}</td>
          <td class="num">{d.exact_sbi_rate:.2f}</td>
          <td class="num">{d.gross_fa_inr:,.2f}</td>
          <td class="num">{d.r115_rate:.2f}</td>
          <td class="num">{d.gross_r115_inr:,.2f}</td>
          <td class="num">{d.wht_r115_inr:,.2f}</td>
          <td>{'CY' if d.in_cy_fa else ''}{'/' if (d.in_cy_fa and d.in_fy_os) else ''}{'FY' if d.in_fy_os else ''}</td>
        </tr>"""
        for d in comp.dividends_all
    )

    sbi_rows = "".join(
        f"""<tr>
          <td>{_e(sr.used_date.isoformat())}</td>
          <td>{_e(sr.currency)}</td>
          <td class="num">{sr.tt_buy:.2f}</td>
          <td>{'Exact' if sr.exact else 'Prev WD'}</td>
          <td>{_e(sr.pdf_page_label)}</td>
        </tr>"""
        for _, sr in sorted(comp.sbi_used.items())[:40]
    )

    audit_rows = "".join(
        f"""<tr>
          <td>{_e(a.timestamp.strftime('%Y-%m-%d %H:%M'))}</td>
          <td>{_e(a.action)}</td>
          <td>{_e(a.actor or '—')}</td>
          <td>{_e(a.reason or '—')}</td>
        </tr>"""
        for a in cf.audit_log[-15:]
    )

    fastds_block = ""
    if fastds:
        fastds_block = f"""
        <div class="section">
          <h2>6. FAST-DS Scheme 2026 &amp; BMA ₹20 Lakh Movable-Asset Check</h2>
          <div class="kpi-grid">
            <div class="kpi"><div class="k-lbl">Snapshot Date</div><div class="k-val">{_e(fastds.valuation_date.strftime('%d-%b-%Y'))}</div></div>
            <div class="kpi"><div class="k-lbl">FBIL Rate (FAQ Q.55)</div><div class="k-val">₹{fastds.fx_rate_used:.4f}</div></div>
            <div class="kpi"><div class="k-lbl">Total Asset Value</div><div class="k-val">{_inr(fastds.total_inr)}</div></div>
            <div class="kpi"><div class="k-lbl">BMA ₹20L Relief</div><div class="k-val">{'APPLIES' if fastds.bma_20l_relief_applies else 'EXCEEDS'}</div></div>
          </div>
          <p class="note"><strong>Category:</strong> {_e(fastds.category_hint)} &nbsp;|&nbsp; <strong>Deadline:</strong> {_e(fastds.deadline.strftime('%d-%b-%Y'))}. {_e(fastds.deadline_note)}<br>
          <strong>Important:</strong> {_e(fastds.note)}</p>
        </div>
        """

    udin_html = '<div class="sig-line"><strong>UDIN:</strong> ____________________________</div>' if branding.show_udin_line else ""
    sig_title = (
        f"For {_e(branding.proprietor_name or 'Proprietor')}"
        if (branding.show_ca_branding and branding.practice_type == PracticeType.PROPRIETORSHIP)
        else (f"For {_e(branding.firm_name or 'Firm')}" if branding.show_ca_branding else "Sign-Off")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Audit Working Paper — {_e(cf.client_label)} AY {_e(cf.assessment_year)}</title>
<style>
  @page {{ size: A4 portrait; margin: 12mm 13mm 14mm 13mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #1e293b; font-size: 9.2pt; line-height: 1.38; margin: 0; }}
  .letterhead {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 3px solid #1B365D; padding-bottom: 10px; margin-bottom: 12px; }}
  .lh-firm {{ font-size: 16pt; font-weight: 700; color: #1B365D; letter-spacing: 0.2px; }}
  .lh-title {{ font-size: 14pt; font-weight: 700; color: #1B365D; }}
  .lh-creds, .lh-sub, .lh-addr {{ font-size: 8.5pt; color: #475569; margin-top: 2px; }}
  .lh-right {{ text-align: right; }}
  .wp-tag {{ display: inline-block; font-size: 8pt; font-weight: 600; background: #EBF1F6; color: #1B365D; padding: 2px 8px; border-radius: 4px; margin-bottom: 4px; }}
  .status-pill {{ display: inline-block; font-size: 8pt; font-weight: 700; padding: 3px 9px; border-radius: 12px; letter-spacing: 0.4px; margin-left: 6px; }}
  .status-pill.locked {{ background: #dcfce7; color: #166534; border: 1px solid #86efac; }}
  .status-pill.draft {{ background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }}
  .meta-box {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 6px; padding: 9px 11px; margin-bottom: 12px; font-size: 8.4pt; }}
  .meta-box strong {{ color: #1B365D; display: block; font-size: 7.4pt; text-transform: uppercase; letter-spacing: 0.4px; }}
  h2 {{ font-size: 10.5pt; color: #1B365D; border-left: 4px solid #1B365D; padding-left: 8px; margin: 14px 0 6px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin: 6px 0 8px; }}
  .kpi {{ border: 1px solid #cbd5e1; border-top: 3px solid #1B365D; border-radius: 4px; padding: 6px 8px; background: #fff; }}
  .k-lbl {{ font-size: 7.3pt; color: #64748b; text-transform: uppercase; }}
  .k-val {{ font-size: 11pt; font-weight: 700; color: #0f172a; margin-top: 2px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 5px 0 8px; font-size: 7.8pt; }}
  th {{ background: #1B365D; color: #fff; padding: 4px 5px; text-align: left; font-weight: 600; }}
  td {{ border-bottom: 1px solid #e2e8f0; padding: 3px 5px; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  tr.tot td {{ background: #EBF1F6; font-weight: 700; border-top: 1.5px solid #1B365D; border-bottom: 1.5px solid #1B365D; }}
  .badge {{ font-size: 7pt; font-weight: 700; padding: 1px 6px; border-radius: 10px; }}
  .badge.pass {{ background: #dcfce7; color: #166534; }}
  .badge.fail {{ background: #fee2e2; color: #991b1b; }}
  .note {{ font-size: 8pt; color: #334155; background: #f8fafc; border-left: 3px solid #d97706; padding: 6px 9px; margin: 6px 0; }}
  .section {{ page-break-inside: avoid; }}
  .page-break {{ page-break-before: always; }}
  .sig-box {{ margin-top: 16px; border-top: 1px solid #cbd5e1; padding-top: 10px; display: grid; grid-template-columns: 1fr 1fr; gap: 20px; font-size: 8.5pt; }}
  .sig-line {{ margin-top: 14px; color: #334155; }}
  .footer-note {{ margin-top: 10px; font-size: 7.2pt; color: #64748b; border-top: 1px dashed #cbd5e1; padding-top: 4px; }}
</style>
</head>
<body>
  {_render_branding_header(branding, cf)}
  <div class="meta-box">
    <div><strong>Client / Assessee</strong>{_e(cf.client_label)} ({_e(cf.client_id)})</div>
    <div><strong>Issuer (Table A3)</strong>{_e(ent.issuer_name)}, {_e(ent.issuer_country)} ({_e(ent.ticker)} / {_e(ent.exchange)})</div>
    <div><strong>Custodian (Table A2)</strong>{_e(ent.custodian_name)}, {_e(ent.custodian_country)}</div>
    <div><strong>Account No. &amp; Open Date</strong>{_e(ent.account_number)} | {_e(ent.account_open_date.strftime('%d-%b-%Y'))}</div>
    <div><strong>Statement Currency &amp; Act</strong>{_e(ccy)} | {_e(cf.governing_act)}</div>
    <div><strong>Prepared / Reviewed</strong>{_e(cf.prepared_by or '—')} / {_e(cf.reviewed_by or '—')}</div>
  </div>

  <div class="section">
    <h2>1. Executive Summary &amp; 5 Hard Reconciliation Gates</h2>
    <div class="kpi-grid">
      <div class="kpi"><div class="k-lbl">Table A3 Initial</div><div class="k-val">{_inr(comp.a3_init_inr)}</div></div>
      <div class="kpi"><div class="k-lbl">Table A3 Peak (Winman)</div><div class="k-val">{_inr(peak_winman_sum)}</div></div>
      <div class="kpi"><div class="k-lbl">Table A3 Closing</div><div class="k-val">{_inr(comp.a3_close_inr)}</div></div>
      <div class="kpi"><div class="k-lbl">Net Capital Gain (FY)</div><div class="k-val">{_inr(comp.ltcg_gain_inr + comp.stcg_gain_inr)}</div></div>
    </div>
    <table>
      <thead><tr><th>Code</th><th>Reconciliation Check</th><th>Status</th><th class="num">Expected</th><th class="num">Actual</th><th>Diff</th></tr></thead>
      <tbody>{gate_rows}</tbody>
    </table>
    <p class="note"><strong>Cross-Schedule FX Reconciliation:</strong> Table A3 Sale Proceeds ({_inr(comp.a3_sale_inr)}, exact settlement-date SBI TTBR) minus Schedule CG FVC ({_inr(comp.ltcg_fvc_inr + comp.stcg_fvc_inr)}, Rule 115 preceding month-end SBI TTBR) = <strong>{_inr(fx_bridge)}</strong>. This difference is purely statutory FX methodology (NOT a data error).</p>
  </div>

  <div class="section">
    <h2>2. Schedule FA Table A2 — Foreign Custodial Account ({_e(ent.custodian_name)})</h2>
    <table>
      <thead><tr><th>Measure</th><th>Reference Date</th><th class="num">Balance ({_e(ccy)})</th><th class="num">INR Value (₹)</th></tr></thead>
      <tbody>
        <tr><td>Opening Cash Balance</td><td>{_e(comp.rules.cy_start.strftime('%d-%b-%Y'))}</td><td class="num">{comp.a2.opening_cash_ccy:,.2f}</td><td class="num">{comp.a2.opening_cash_inr:,.2f}</td></tr>
        <tr><td>Peak Balance (Incl. Sale Pass-Through)</td><td>{_e(comp.a2.peak_cash_incl_wire_date.strftime('%d-%b-%Y'))}</td><td class="num">{comp.a2.peak_cash_incl_wire_ccy:,.2f}</td><td class="num">{comp.a2.peak_cash_incl_wire_inr:,.2f}</td></tr>
        <tr><td>Peak Balance (Excl. Sale Pass-Through)</td><td>{_e(comp.a2.peak_cash_excl_wire_date.strftime('%d-%b-%Y'))}</td><td class="num">{comp.a2.peak_cash_excl_wire_ccy:,.2f}</td><td class="num">{comp.a2.peak_cash_excl_wire_inr:,.2f}</td></tr>
        <tr><td>Closing Cash Balance</td><td>{_e(comp.rules.cy_end.strftime('%d-%b-%Y'))}</td><td class="num">{comp.a2.closing_cash_ccy:,.2f}</td><td class="num">{comp.a2.closing_cash_inr:,.2f}</td></tr>
        <tr><td>CY Gross Dividends / Sale Proceeds</td><td>CY {_e(comp.rules.cy_start.year)}</td><td class="num">{comp.a2.cy_gross_div_ccy:,.2f} / {comp.a2.cy_sale_proceeds_ccy:,.2f}</td><td class="num">{comp.a2.cy_gross_div_inr:,.2f} / {comp.a2.cy_sale_proceeds_inr:,.2f}</td></tr>
      </tbody>
    </table>
  </div>

  <div class="section">
    <h2>3. Schedule CG (Rule 115) &amp; Schedule OS / Form 67 FTC</h2>
    <table>
      <thead><tr><th>Head / Class</th><th class="num">Lots</th><th class="num">Sale FVC (₹)</th><th class="num">Cost Basis (₹)</th><th class="num">Net Gain / Income (₹)</th><th class="num">WHT / Relief (₹)</th></tr></thead>
      <tbody>
        <tr><td>LTCG (&gt; 24m, s. 112(1)(a) 12.5% no indexation)</td><td class="num">{comp.ltcg_lots_count}</td><td class="num">{comp.ltcg_fvc_inr:,.2f}</td><td class="num">{comp.ltcg_cost_inr:,.2f}</td><td class="num">{comp.ltcg_gain_inr:,.2f}</td><td class="num">—</td></tr>
        <tr><td>STCG (≤ 24m, Slab Rate, NOT s. 111A)</td><td class="num">{comp.stcg_lots_count}</td><td class="num">{comp.stcg_fvc_inr:,.2f}</td><td class="num">{comp.stcg_cost_inr:,.2f}</td><td class="num">{comp.stcg_gain_inr:,.2f}</td><td class="num">—</td></tr>
        <tr><td>Schedule OS — Foreign Dividends (FY)</td><td class="num">{sum(1 for d in comp.dividends_all if d.in_fy_os)}</td><td class="num">—</td><td class="num">—</td><td class="num">{comp.fy_os_gross_inr:,.2f}</td><td class="num">{comp.fy_os_wht_inr:,.2f} / {_inr(comp.ftc_relief_inr, 0)}</td></tr>
      </tbody>
    </table>
    <p class="note"><strong>Indian Holding-Period Law:</strong> Under s. 2(42A) (as amended by Finance (No. 2) Act, 2024 w.e.f. 23-Jul-2024), shares NOT listed on a recognized Indian stock exchange require strictly MORE than 24 calendar months for LTCG (e.g., 15-Jun-2023 → 13-Jun-2025 = 729 days = STCG despite Winman's month-rounding alert).</p>
  </div>

  <div class="page-break"></div>

  <div class="section">
    <h2>4. Schedule FA Table A3 — Utility Entry Schedule ({len(comp.a3_grouped)} Rows, {len(comp.a3_lots)} Lots)</h2>
    <table>
      <thead><tr><th>Acq Date</th><th>Status</th><th class="num">Units</th><th class="num">Initial (₹)</th><th class="num">Peak (₹)</th><th class="num">Closing (₹)</th><th class="num">Gross Div (₹)</th><th class="num">Sale Proc. (₹)</th></tr></thead>
      <tbody>
        {a3_rows}
        <tr class="tot"><td colspan="2">TOTAL ({len(comp.a3_grouped)} rows)</td><td class="num">{comp.sold_units + comp.held_units:.6f}</td><td class="num">{int(r0(comp.a3_init_inr)):,}</td><td class="num">{int(peak_winman_r0):,}</td><td class="num">{int(r0(comp.a3_close_inr)):,}</td><td class="num">{int(r0(comp.a3_div_inr)):,}</td><td class="num">{int(r0(comp.a3_sale_inr)):,}</td></tr>
      </tbody>
    </table>
  </div>

  <div class="section">
    <h2>5. Dividend Cross-Walk (CY Schedule FA vs. FY Schedule OS)</h2>
    <table>
      <thead><tr><th>Pay Date</th><th>Ex-Div</th><th class="num">Gross</th><th class="num">WHT</th><th class="num">Exact SBI</th><th class="num">FA Gross (₹)</th><th class="num">R115 Rate</th><th class="num">OS Gross (₹)</th><th class="num">OS WHT (₹)</th><th>Period</th></tr></thead>
      <tbody>{div_rows}</tbody>
    </table>
  </div>

  {fastds_block}

  <div class="section">
    <h2>7. SBI Reference Rate Verification (Sample — Max 40 Dates)</h2>
    <p class="note">SBI swapped page order in Dec 2023: PDFs dated ≤ 30-Nov-2023 show the ₹10–20 Lakhs reference table on <strong>Page 2</strong>; PDFs dated Dec 2023+ show it on <strong>Page 1</strong>.</p>
    <table>
      <thead><tr><th>Used Date</th><th>CCY</th><th class="num">TT Buy (₹)</th><th>Match</th><th>Reference Page</th></tr></thead>
      <tbody>{sbi_rows}</tbody>
    </table>
  </div>

  <div class="section">
    <h2>8. Audit Trail &amp; Sign-Off</h2>
    <table>
      <thead><tr><th>Timestamp</th><th>Action</th><th>Actor</th><th>Reason / Note</th></tr></thead>
      <tbody>{audit_rows}</tbody>
    </table>
    <div class="sig-box">
      <div><strong>Prepared by:</strong> {_e(cf.prepared_by or '____________________')}<br><div class="sig-line"><strong>Source SHA-256:</strong> {_e(cf.source_sha256[:24] + '...' if cf.source_sha256 else 'N/A')}</div></div>
      <div><strong>{sig_title}</strong><br><div class="sig-line"><strong>Reviewed by:</strong> {_e(cf.reviewed_by or '____________________')}</div>{udin_html}</div>
    </div>
  </div>
  <div class="footer-note">Generated deterministically by ForeignAssetDesk (100% Decimal arithmetic). Sold lots are excluded automatically upon rolling forward to next Assessment Year. Verify official CBDT notifications before filing.</div>
</body>
</html>
"""


def export_audit_pdf(
    cf: CaseFile,
    comp: ITR3Computation,
    recon: ReconciliationReport,
    fastds: Optional[FASTDSValuationResult],
    branding: BrandingSettings,
    out_pdf: Path,
) -> Path:
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    html_path = out_pdf.with_suffix(".html")
    html_str = render_audit_html(cf, comp, recon, fastds, branding)
    html_path.write_text(html_str, encoding="utf-8")

    browser = _find_browser()
    if not browser:
        raise RuntimeError("No headless Chrome or Edge browser found to render PDF. Download the HTML working paper instead.")
    cmd = [
        browser,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--no-pdf-header-footer",
        f"--print-to-pdf={str(out_pdf)}",
        html_path.as_uri(),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    if not out_pdf.exists() or out_pdf.stat().st_size == 0:
        raise RuntimeError(f"Headless PDF render failed: {res.stderr or res.stdout}")
    return out_pdf
