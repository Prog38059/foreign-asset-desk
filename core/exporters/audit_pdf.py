"""Zero-Gap Big-4-Style Audit Working Paper HTML + Headless Chrome PDF Exporter.

100% deterministic (ZERO AI / zero hallucination risk):
- Uses AY-versioned statutory citations & static CA-verified DTAA lookup from rules_registry.py
- Smart natural pagination: hard breaks only after Cover, before Table A2/A3, and before Appendix A
- Full Sec 1 (14 statutory rows), Sec 2 (8-Step SOP + SBI swap), Sec 3 (5 Gates + FX Bridge),
  Sec 4A (Table A2 + 2-col full CY ledger), Sec 4B (Table A3 dual Exact + Rounded),
  Sec 4C-4F (Quarterly OS, CG + dynamic lot boundary check, 3-row FSI/TR/Form 67 + worked FTC,
  complete dividend matrix), Sec 5 (Winman entry notes), Sec 6 (Prior Years, FAST-DS 2026,
  Reviewer Notes & CA Filing Checklist), Appendix A (ALL SBI dates w/ PDF links) & Appendix B (3-box Sign-Off)
"""
from __future__ import annotations

import datetime as dt
import html
import shutil
import subprocess
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Optional

from core.exporters.helpers import (
    PriorYearSnapshot,
    compute_prior_year_snapshots,
    compute_quarterly_os,
    sbi_page_short,
)
from core.fastds_engine import FASTDSValuationResult
from core.fx_market import MarketOHLCStore, SBIRateStore
from core.itr3_engine import ITR3Computation
from core.ledger import r0
from core.reconcile import ReconciliationReport
from core.rules_registry import get_dtaa_info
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


def _render_firm_strip(branding: BrandingSettings, cf: CaseFile) -> str:
    if not branding.show_ca_branding:
        return ""
    if branding.practice_type == PracticeType.PROPRIETORSHIP:
        name = branding.proprietor_name or branding.firm_name or "Chartered Accountant"
        creds = "Chartered Accountant (Proprietor)" + (
            f" &nbsp;|&nbsp; M. No. {_e(branding.membership_no)}" if branding.membership_no else ""
        )
    else:
        name = branding.firm_name or "Chartered Accountants"
        frn = f"FRN: {_e(branding.frn)}" if branding.frn else ""
        parts = f"Partners: {_e(', '.join(branding.partner_names))}" if branding.partner_names else ""
        creds = " &nbsp;|&nbsp; ".join(x for x in ["Chartered Accountants", frn, parts] if x)
    addr = f" &nbsp;|&nbsp; {_e(branding.address)}" if branding.address else ""
    wp = f'<span class="wp-chip">WP Ref: {_e(cf.wp_ref)}</span>' if (branding.auto_wp_ref and cf.wp_ref) else ""
    return f"""
    <div class="firm-strip">
      <div><strong>{_e(name)}</strong> <span class="fs-sub">&nbsp;—&nbsp; {creds}{addr}</span></div>
      <div>{wp}</div>
    </div>
    """


def render_audit_html(
    cf: CaseFile,
    comp: ITR3Computation,
    recon: ReconciliationReport,
    fastds: Optional[FASTDSValuationResult],
    branding: BrandingSettings,
    sbi_store: Optional[SBIRateStore] = None,
    ohlc_store: Optional[MarketOHLCStore] = None,
    prior_snapshots: Optional[list[PriorYearSnapshot]] = None,
) -> str:
    if prior_snapshots is None:
        prior_snapshots = compute_prior_year_snapshots(cf, sbi_store, ohlc_store)

    ent = cf.data.entity
    ccy = ent.quote_currency.value
    rules = comp.rules
    dtaa = get_dtaa_info(ent.issuer_country)
    wp_disp = cf.wp_ref if (branding.auto_wp_ref and cf.wp_ref) else "N/A"
    fx_bridge = comp.a3_sale_inr - (comp.ltcg_fvc_inr + comp.stcg_fvc_inr)
    peak_win_sum = sum((g.peak_inr_winman for g in comp.a3_grouped), Decimal("0"))
    ltcg_base_tax = r0(max(Decimal("0"), comp.ltcg_gain_inr) * Decimal("0.125"))

    # Dynamic CG lot boundary spans (computed directly from actual sold lots!)
    lt_lots = [x for x in comp.cg_lots if x.classification == "LTCG"]
    st_lots = [x for x in comp.cg_lots if x.classification == "STCG"]
    lt_span = f"{min(x.holding_days for x in lt_lots)} – {max(x.holding_days for x in lt_lots)} d" if lt_lots else "—"
    st_span = f"{min(x.holding_days for x in st_lots)} – {max(x.holding_days for x in st_lots)} d" if st_lots else "—"
    boundary_note = ""
    if st_lots:
        max_st = max(st_lots, key=lambda x: x.holding_days)
        boundary_note += (
            f"Longest STCG lot: <strong>{max_st.acq_date.strftime('%d-%b-%Y')} &rarr; {max_st.sale_date.strftime('%d-%b-%Y')} "
            f"({max_st.holding_days} days, &le; 24 calendar months)</strong>. "
        )
    if lt_lots:
        min_lt = min(lt_lots, key=lambda x: x.holding_days)
        boundary_note += (
            f"Shortest LTCG lot: <strong>{min_lt.acq_date.strftime('%d-%b-%Y')} &rarr; {min_lt.sale_date.strftime('%d-%b-%Y')} "
            f"({min_lt.holding_days} days, &gt; 24 calendar months)</strong>."
        )

    top_header = (
        f"AUDIT WORKING PAPER  |  ITR-3 AY {cf.assessment_year} ({ent.issuer_name.upper()} — {ent.exchange}: {ent.ticker})"
    ).replace('"', "'")
    bot_left = (
        f"Confidential — WP Ref: {wp_disp}  |  A/c: {ent.account_number}  |  "
        f"Status: {cf.status.value} v{cf.version}  |  {dt.date.today().strftime('%d-%b-%Y')}"
    ).replace('"', "'")

    # Section 3: Reconciliation Gates
    gate_rows = "".join(
        f"""<tr>
          <td class="ctr"><strong>{_e(g.code)}</strong></td>
          <td>{_e(g.title)}</td>
          <td class="ctr"><span class="pill {'p-ok' if g.passed else 'p-red'}">{'PASS' if g.passed else 'FAIL'}</span></td>
          <td class="num">{_e(g.expected)}</td>
          <td class="num">{_e(g.actual)}</td>
          <td class="tiny">{_e(g.diff)}</td>
        </tr>"""
        for g in recon.gates
    )

    # Section 4A: Table A2 Ledger (compact 2-col side-by-side)
    a2_all = [
        f"""<tr class="{'warnrow' if ev.flow_type == 'SALE' else ('held' if i == len(comp.a2.events) - 1 else '')}">
          <td>{_e(ev.tx_date.strftime('%d-%b-%y'))}</td>
          <td class="tiny">{_e(ev.description[:26])}</td>
          <td class="num">{ev.cash_flow_ccy:,.2f}</td>
          <td class="num">{ev.running_ccy:,.2f}</td>
          <td class="num">{ev.sbi_rate:.2f}</td>
          <td class="num">{int(r0(ev.running_inr)):,}</td>
        </tr>"""
        for i, ev in enumerate(comp.a2.events)
    ]
    a2_mid = (len(a2_all) + 1) // 2
    a2_left = "".join(a2_all[:a2_mid])
    a2_right = "".join(a2_all[a2_mid:])

    # Section 4B: Table A3 dual Exact + Rounded rows
    a3_rows = []
    rn_i = rn_p = rn_c = rn_d = rn_s = 0
    for idx, g in enumerate(comp.a3_grouped, 1):
        pk_u = g.peak_inr_winman if cf.use_exact_peak_floor_sale else g.peak_inr
        star = "*" if pk_u != g.peak_inr else ""
        ri, rp, rc, rd, rs = int(r0(g.init_inr)), int(r0(pk_u)), int(r0(g.closing_inr)), int(r0(g.div_inr)), int(r0(g.sale_inr))
        rn_i += ri; rn_p += rp; rn_c += rc; rn_d += rd; rn_s += rs
        a3_rows.append(
            f"""<tr class="{'held' if g.status == 'HELD' else ''}">
              <td class="ctr">{idx}</td><td>{_e(g.acq_date.strftime('%d-%b-%Y'))}</td><td class="ctr">{_e(g.status)}</td>
              <td class="num">{g.units:.6f}</td>
              <td class="num">{g.init_inr:,.2f}</td><td class="num">{g.peak_inr:,.2f}{star}</td><td class="num">{g.closing_inr:,.2f}</td><td class="num">{g.div_inr:,.2f}</td><td class="num">{g.sale_inr:,.2f}</td>
              <td class="num">{ri:,}</td><td class="num">{rp:,}</td><td class="num">{rc:,}</td><td class="num">{rd:,}</td><td class="num">{rs:,}</td>
            </tr>"""
        )

    # Section 4C: Schedule OS Quarterly Breakup + FY payouts
    q_os = compute_quarterly_os(comp)
    fy_div_rows = "".join(
        f"""<tr>
          <td>{_e(d.pay_date.strftime('%d-%b-%Y'))}</td>
          <td>{_e(d.ex_div_date.strftime('%d-%b-%Y') if d.ex_div_date else '—')}</td>
          <td>{_e(d.r115_date.strftime('%d-%b-%Y'))}</td>
          <td class="num">{d.r115_rate:.2f}</td>
          <td class="num">{d.gross_ccy:.2f}</td>
          <td class="num">{d.gross_r115_inr:,.2f}</td>
          <td class="num"><strong>{int(r0(d.gross_r115_inr)):,}</strong></td>
          <td>{_e(d.os_bucket)}</td>
          <td class="num">{d.wht_ccy:.2f} / {_inr(d.wht_r115_inr, 0)}</td>
        </tr>"""
        for d in comp.dividends_all
        if d.in_fy_os
    )
    q_summary = " &nbsp;|&nbsp; ".join(f"{_e(b)}: <strong>₹{int(r0(g)):,}</strong>" for b, g, _ in q_os)

    # Section 4E: Worked FTC Example (uses client's rate if set, else illustrates 10.40%)
    ex_rate = cf.average_tax_rate_pct if cf.average_tax_rate_pct is not None else Decimal("10.40")
    ex_tax_in = r0(comp.fy_os_gross_inr * (ex_rate / Decimal("100")))
    ex_wht_r0 = r0(comp.fy_os_wht_inr)
    ex_relief = min(ex_wht_r0, ex_tax_in)
    ftc_note_lbl = "Applied Calculation" if cf.average_tax_rate_pct is not None else "Illustrative Example (enter Avg Rate % to lock)"

    # Section 4F: Complete Historical Dividend Matrix
    all_div_rows = "".join(
        f"""<tr class="{'held' if (d.in_cy_fa and d.in_fy_os) else ('warnrow' if (not d.in_cy_fa and not d.in_fy_os) else '')}">
          <td>{_e(d.pay_date.strftime('%d-%b-%Y'))}</td>
          <td>{_e(d.ex_div_date.strftime('%d-%b-%Y') if d.ex_div_date else '—')}</td>
          <td class="num">{d.gross_ccy:.2f}</td>
          <td class="num">{d.wht_ccy:.2f}</td>
          <td class="num">{d.net_ccy:.2f}</td>
          <td class="num">{d.exact_sbi_rate:.2f} / {_inr(d.gross_fa_inr, 0)}</td>
          <td class="num">{d.r115_rate:.2f} / {_inr(d.gross_r115_inr, 0)}</td>
          <td>{'<strong>CY FA + FY OS</strong>' if (d.in_cy_fa and d.in_fy_os) else ('<strong>CY FA only</strong>' if d.in_cy_fa else ('<strong>FY OS only</strong>' if d.in_fy_os else 'PRIOR YR'))}</td>
        </tr>"""
        for d in comp.dividends_all
    )

    # Section 6: Prior Years
    prior_rows = "".join(
        f"""<tr class="held">
          <td>{_e(ps.as_of_date.strftime('%d-%b-%Y'))} ({_e(ps.ay_label)})</td>
          <td class="num">{ps.units_held:.6f}</td>
          <td class="num">{ps.bv_ccy:,.2f}</td>
          <td class="num">{ps.close_price_ccy:.2f}</td>
          <td class="num">{ps.securities_ccy:,.2f}</td>
          <td class="num">{ps.cash_ccy:,.2f}</td>
          <td class="num">{ps.total_ccy:,.2f}</td>
          <td class="num">{ps.sbi_rate:.2f}</td>
          <td class="num"><strong>{int(r0(ps.total_inr)):,}</strong></td>
          <td class="ctr">{'≤ ₹20L' if ps.total_inr <= Decimal('2000000') else 'EXCEEDS'}</td>
        </tr>"""
        for ps in prior_snapshots
    ) or '<tr><td colspan="10" class="ctr">Single-year statement — no prior calendar-year snapshots inside this file.</td></tr>'

    # Optional Reviewer Notes box (Item 3!)
    reviewer_notes_html = ""
    if cf.reviewer_notes.strip():
        reviewer_notes_html = f"""
        <div class="box box-info">
          <strong>REVIEWER NOTES / SPECIAL OBSERVATIONS:</strong><br>
          {_e(cf.reviewer_notes).replace(chr(10), '<br>')}
        </div>
        """

    # Appendix A: ALL SBI dates split into 2 side-by-side compact tables
    sbi_all_html = []
    for k, sr in sorted(comp.sbi_used.items()):
        pg_tag = sbi_page_short(sr.pdf_page_label)
        ex_cls = " class='warnrow'" if not sr.exact else ""
        link_html = f"<a href='{_e(sr.source_url)}'>{_e(sr.used_date.isoformat())}.pdf</a>" if sr.source_url else "Override"
        sbi_all_html.append(
            f"<tr{ex_cls}><td>{_e(sr.requested_date.strftime('%d-%b-%y'))}</td>"
            f"<td>{_e(sr.used_date.strftime('%d-%b-%y'))}</td>"
            f"<td class='ctr'>{'Y' if sr.exact else 'PW'}</td>"
            f"<td class='num'><b>{sr.tt_buy:.2f}</b></td>"
            f"<td class='ctr'>{pg_tag}</td>"
            f"<td class='tiny'>{link_html}</td></tr>"
        )
    mid = (len(sbi_all_html) + 1) // 2
    sbi_left = "".join(sbi_all_html[:mid])
    sbi_right = "".join(sbi_all_html[mid:])

    # Optional Sec 1 (Full 14-row Statutory Framework + DTAA!) & Sec 2 (8-Step SOP)
    legal_sop_html = ""
    if branding.include_legal_sop:
        legal_sop_html = f"""
        <h2><span class="sec-num">SECTION 1</span>Statutory &amp; Legal Framework ({_e(cf.governing_act)})</h2>
        <p style="margin:2px 0 5px;font-size:7.3pt;"><strong>Governing Law:</strong> Assessment Year <strong>{_e(cf.assessment_year)}</strong> ({_e(rules.fy_start.strftime('%d-%b-%Y'))} to {_e(rules.fy_end.strftime('%d-%b-%Y'))}) is governed by the <strong>{_e(cf.governing_act)}</strong> and <strong>{_e(rules.rules_citation)}</strong>. <em>(Verify notified section mappings for AY 2027–28+ under the Income-tax Act, 2025.)</em></p>
        <table class="compact">
          <thead><tr><th style="width:20%">Section / Rule</th><th style="width:23%">Subject / Provision</th><th style="width:57%">Application to {_e(ent.issuer_name)} ({_e(ent.exchange)}: {_e(ent.ticker)})</th></tr></thead>
          <tbody>
            <tr><td><strong>{_e(rules.cite_global_income)}</strong></td><td>Scope of Total Income (ROR)</td><td>Taxes <strong>global income</strong> of a Resident and Ordinarily Resident (ROR) in India, regardless of where shares are listed, held, or sold. Foreign dividends, employer share match, and overseas capital gains are fully taxable in India.</td></tr>
            <tr><td><strong>{_e(rules.cite_cg_charge)}</strong></td><td>Capital Gains Computation</td><td>Gains on foreign share transfers are computed strictly under Indian law: <strong>Full Value of Consideration &minus; Cost of Acquisition (Book Value / FMV on vest)</strong> &minus; transfer expenses. No foreign wash-sale or cost-basis rules apply.</td></tr>
            <tr><td><strong>{_e(rules.cite_stca_def)}</strong></td><td>STCA — 24-Month Rule</td><td>The <strong>12-month proviso</strong> applies <em>only</em> to securities listed on a <strong>recognized stock exchange in India</strong> (SCRA s. 2(39)). Foreign exchanges ({_e(ent.exchange)}) are excluded; hence shares held <strong>&le; 24 calendar months</strong> are short-term.</td></tr>
            <tr><td><strong>{_e(rules.cite_ltca_def)}</strong></td><td>LTCA — &gt; 24 Calendar Months</td><td>Defines LTCA as any capital asset not short-term — strictly <strong>more than 24 calendar months</strong> (exact leap-year calendar test). E.g., 15-Jun-2023 &rarr; 13-Jun-2025 (729 days) = <strong>STCG</strong>; 15-May-2023 &rarr; 13-Jun-2025 (760 days) = <strong>LTCG</strong>.</td></tr>
            <tr><td><strong>{_e(rules.cite_ltcg_rate)}</strong></td><td>LTCG Tax Rate (Resident)</td><td>Taxes foreign-share LTCG at a flat <strong>12.5% without indexation</strong> (plus surcharge &amp; 4% cess). <strong>s. 112A</strong> (and its ₹1.25L exemption) does <strong>not</strong> apply because no Indian STT is paid.</td></tr>
            <tr><td><strong>Normal Slab Rate</strong><br><em>(s. 111A N/A)</em></td><td>STCG Tax Rate</td><td>Because overseas trades do not suffer Indian STT, <strong>s. 111A (20%)</strong> does not apply. Foreign STCG is added to normal income and taxed at applicable <strong>slab rates</strong> (Old or New Regime).</td></tr>
            <tr><td><strong>{_e(rules.cite_dividends)}</strong></td><td>Foreign Dividends (OS)</td><td><strong>Gross dividend</strong> (before foreign WHT, <em>never</em> net DRIP) is taxable under <em>Income from Other Sources</em> at slab rate. Only interest on borrowing to earn dividend is deductible (capped at 20%).</td></tr>
            <tr><td><strong>{_e(rules.cite_schedule_fa)}</strong></td><td>Mandatory Schedule FA</td><td>Every ROR holding or having signing authority/beneficial interest in any foreign asset at <em>any time during CY {_e(rules.cy_start.year)}</em> must file an ITR and report Schedule FA, even if total income is below exemption limit or no sale occurred.</td></tr>
            <tr><td><strong>Section 90 &amp;<br>{_e(dtaa.country_label)}</strong></td><td>{_e(dtaa.div_article)} (Div) &amp;<br>{_e(dtaa.cg_article)} (CG)</td><td><strong>Dividends ({_e(dtaa.div_article)}):</strong> {_e(dtaa.div_wht_note)}<br><strong>Capital Gains ({_e(dtaa.cg_article)}):</strong> {_e(dtaa.cg_note)} <em>(Verify TRC &amp; treaty text before filing.)</em></td></tr>
            <tr><td><strong>{_e(rules.cite_fx_income)}</strong></td><td>FX Rate — Income Schedules</td><td>Prescribes the <strong>SBI TT Buying Rate (TTBR)</strong> on the <em>&ldquo;specified date&rdquo;</em> — last day of the calendar month immediately preceding transfer or dividend receipt (used for Schedules CG, OS &amp; FSI).</td></tr>
            <tr><td><strong>CBDT Schedule FA</strong><br><em>Instructions</em></td><td>FX Rate — Assets (A2 / A3)</td><td>Converts Initial Value, Peak Value, Closing Value, Gross Income, and Sale Proceeds into INR using the <strong>exact-date SBI TTBR</strong> (nearest preceding working day if holiday).</td></tr>
            <tr><td><strong>{_e(rules.cite_ftc)}</strong></td><td>Foreign Tax Credit (FTC)</td><td>Credit per country &amp; source equals the <strong>lower of</strong> foreign tax paid and Indian tax payable on that income (Average Tax Rate formula). <strong>Form 67</strong> must be e-filed <em>prior to</em> furnishing the ITR.</td></tr>
            <tr><td><strong>{_e(rules.cite_bma_20l_relief)}</strong></td><td>Penalties &amp; ₹20L Relief</td><td>Omission attracts ₹10L/year penalty u/s 43. Aggregate <strong>foreign movable assets &le; ₹20 lakh</strong> are excluded from ss. 42/43 penalty &amp; s. 50 prosecution w.e.f. <strong>01-Oct-2024</strong>. <em>(Does NOT excuse undisclosed foreign income!)</em></td></tr>
            <tr><td><strong>s. 139(5) / s. 234-I</strong><br><em>&amp; s. 17(2) Check</em></td><td>Revision Window &amp;<br>Employer Match Perquisite</td><td>Belated / fee-free revised AY 2026–27 return window ends <strong>{_e(rules.fee_free_revision_end.strftime('%d-%b-%Y'))}</strong> (s. 234-I fee ₹1,000 / ₹5,000 applies up to {_e(rules.revised_deadline.strftime('%d-%b-%Y'))}). Confirm any <strong>employer-matched / RSU shares</strong> were taxed as perquisite in <strong>Form 16 Part B</strong>.</td></tr>
          </tbody>
        </table>

        <h3>1.2 Entity Master Inputs &amp; Currency Decision Matrix</h3>
        <table class="compact">
          <thead><tr><th style="width:22%">ITR-3 Field</th><th style="width:36%">Verified Value</th><th style="width:42%">Rationale / Compliance Basis</th></tr></thead>
          <tbody>
            <tr><td><strong>Conversion Currency</strong></td><td><strong>{_e(ccy)} &rarr; INR (SBI TTBR)</strong></td><td>Strictly follows statement / exchange quote currency — never inferred from issuer or custodian country.</td></tr>
            <tr><td><strong>Table A3 — Issuer</strong></td><td><strong>{_e(ent.issuer_country)}</strong> | {_e(ent.issuer_name)} | {_e(ent.issuer_nature)}</td><td>ASCII-safe address: <code>{_e(ent.issuer_address)}</code> ({_e(ent.issuer_zip)}) — prevents JSON schema errors.</td></tr>
            <tr><td><strong>Table A2 — Custodian</strong></td><td><strong>{_e(ent.custodian_country)}</strong> | {_e(ent.custodian_name)}</td><td><code>{_e(ent.custodian_address)}</code> ({_e(ent.custodian_zip)}) | A/c <code>{_e(ent.account_number)}</code> (Open: {_e(ent.account_open_date.strftime('%d-%b-%Y'))}).</td></tr>
            <tr><td><strong>Residential &amp; Regime</strong></td><td><strong>{_e(cf.residential_status)}</strong> | {_e(cf.tax_regime)} Tax Regime</td><td>{'Mandatory Schedule FA applies (ROR).' if cf.residential_status == 'ROR' else 'Verify Schedule FA applicability for RNOR / NR.'}</td></tr>
          </tbody>
        </table>

        <h2 style="margin-top:9px"><span class="sec-num">SECTION 2</span>Standard Operating Procedure (8-Step Replicable Methodology)</h2>
        <table class="compact">
          <thead><tr><th style="width:6%">Step</th><th style="width:22%">Procedure</th><th style="width:54%">Exact Control &amp; Deterministic Rule</th><th style="width:18%">Audit Evidence</th></tr></thead>
          <tbody>
            <tr><td class="ctr"><strong>1</strong></td><td><strong>Source Ingestion</strong></td><td>Parsed via isolated adapter (<code>{_e(cf.data.adapter_name)}</code>) into canonical Pydantic <code>Decimal</code> schema. Source SHA-256 recorded.</td><td>Source Doc &amp; Hash</td></tr>
            <tr><td class="ctr"><strong>2</strong></td><td><strong>5 Hard Reconciliation Gates</strong></td><td>Units (G1), Book Value (G2), Cash Ledger (G3), Div/WHT (G4), and Sale Proceeds (G5) must ALL pass before lock or export.</td><td>Section 3 / Tab 8</td></tr>
            <tr><td class="ctr"><strong>3</strong></td><td><strong>FIFO Lot Matching</strong></td><td>Strict chronological FIFO per plan bucket (Additional, Basic Ee/Er, RSU, ESPP, DRIP, Splits) with <code>ROUND_HALF_UP</code> precision.</td><td>Excel Tab 3</td></tr>
            <tr><td class="ctr"><strong>4</strong></td><td><strong>Market Price &amp; Peak Check</strong></td><td>Unadjusted daily OHLC for <strong>{_e(ent.exchange)}: {_e(ent.ticker)}</strong>. Peak floored at Initial Value whenever intraday high &lt; fill price.</td><td>OHLC Frozen JSON</td></tr>
            <tr><td class="ctr"><strong>5</strong></td><td><strong>SBI TTBR Reference Page</strong></td><td>Official <strong>₹10–20 Lakhs &ldquo;(To be used as reference rates)&rdquo;</strong> card: <strong>Page 2</strong> (&le; 30-Nov-2023) vs. <strong>Page 1</strong> (Dec 2023+).</td><td>Appendix A / Tab 7</td></tr>
            <tr><td class="ctr"><strong>6</strong></td><td><strong>CY vs. FY Cutoff Split</strong></td><td>Schedule FA strictly uses CY {_e(rules.cy_start.year)}; CG/OS/FSI/Form 67 strictly use FY {_e(rules.fy_start.year)}–{str(rules.fy_end.year)[-2:]}.</td><td>Section 4F Matrix</td></tr>
            <tr><td class="ctr"><strong>7</strong></td><td><strong>Exact Dividend Allocation</strong></td><td>CY gross dividends allocated pro-rata by plan bucket with last-lot rounding plug so lot sum == exact event sum (zero drift).</td><td>Section 4B / Tab 2</td></tr>
            <tr><td class="ctr"><strong>8</strong></td><td><strong>Lock, Freeze &amp; Roll Forward</strong></td><td>Finalize &amp; Lock freezes SBI/OHLC snapshots locally for 10-yr audit proof; Roll Forward carries ONLY unsold lots next year.</td><td>frozen_rates/</td></tr>
          </tbody>
        </table>
        <div class="box box-info">
          <strong>SBI Forex Card Dec-2023 Page-Order Swap (Verified Across 98 Raw PDFs):</strong>
          For PDFs dated <strong>&le; 30-Nov-2023</strong>, Page 1 shows <em>&lt; ₹10 Lakhs</em> (₹0.35 lower) and <strong>Page 2</strong> shows <em>₹10–20 Lakhs &ldquo;(To be used as reference rates)&rdquo;</em>. From <strong>Dec 2023 onward</strong>, SBI moved <em>₹10–20 Lakhs Reference</em> to <strong>Page 1</strong>. Every date is tagged automatically (<code>P1</code> vs <code>P2</code>) in Appendix A &amp; Tab 7.
        </div>
        """

    deadline_box = ""
    if fastds:
        deadline_box = f"""
        <div class="box box-warn">
          <strong>KEY DEADLINE NOTICE (AY {_e(cf.assessment_year)}):</strong>
          Fee-free <strong>s. 139(4)/(5)</strong> ITR revision/belated deadline: <strong>{_e(rules.fee_free_revision_end.strftime('%d-%b-%Y'))}</strong> (s. 234-I fee ₹1,000 / ₹5,000 applies up to {_e(rules.revised_deadline.strftime('%d-%b-%Y'))}).
          &nbsp;|&nbsp; <strong>FAST-DS Scheme 2026 Form 1:</strong> extended to <strong>{_e(fastds.deadline.strftime('%d-%b-%Y'))}</strong> <em>(verify formal CBDT gazette notification amending Notif. 114/2026)</em>.
        </div>
        """

    fastds_html = ""
    if fastds:
        fastds_html = f"""
        <div class="box {'box-ok' if fastds.bma_20l_relief_applies else 'box-red'}">
          <strong>FAST-DS SCHEME 2026 &amp; BMA ₹20L MOVABLE-ASSET CHECK ({_e(fastds.valuation_date.strftime('%d-%b-%Y'))}):</strong><br>
          Units Held: <strong>{fastds.units_on_val_date:.6f}</strong> &nbsp;|&nbsp; Price: <strong>{_e(fastds.currency)} {fastds.market_price_ccy:.2f}</strong> &nbsp;|&nbsp; MV + Cash: <strong>{_e(fastds.currency)} {fastds.total_ccy:,.2f}</strong> &nbsp;|&nbsp; FBIL Rate (FAQ Q.55): <strong>₹{fastds.fx_rate_used:.4f}</strong> &nbsp;|&nbsp; Value: <strong>{_inr(fastds.total_inr)}</strong><br>
          Other Foreign Movable Assets: <strong>{_inr(fastds.other_foreign_movable_assets_inr)}</strong> &nbsp;|&nbsp; Aggregate: <strong>{_inr(fastds.aggregate_movable_assets_inr)}</strong> &nbsp;|&nbsp; BMA ₹20L Relief: <strong>{'APPLIES' if fastds.bma_20l_relief_applies else 'EXCEEDS CAP'}</strong> &nbsp;|&nbsp; Category: <strong>{_e(fastds.category_hint)}</strong><br>
          <span class="tiny">Deadline: <strong>{_e(fastds.deadline.strftime('%d-%b-%Y'))}</strong> — {_e(fastds.deadline_note)} {_e(fastds.note)}</span>
        </div>
        """

    audit_rows = "".join(
        f"<tr><td>{_e(a.timestamp.strftime('%Y-%m-%d %H:%M'))}</td><td><strong>{_e(a.action)}</strong></td><td>{_e(a.actor or '—')}</td><td>{_e(a.reason or '—')}</td></tr>"
        for a in cf.audit_log[-8:]
    )

    udin_line = "UDIN: ________________________" if branding.show_udin_line else ""
    partner_hdr = (
        f"{_e(branding.proprietor_name or 'Proprietor')} (M. No. {_e(branding.membership_no or '—')})"
        if (branding.show_ca_branding and branding.practice_type == PracticeType.PROPRIETORSHIP)
        else (f"{_e(branding.firm_name or 'Firm')} (FRN: {_e(branding.frn or '—')})" if branding.show_ca_branding else "Partner / CA Sign-Off")
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Audit Working Paper — {_e(cf.client_label)} AY {_e(cf.assessment_year)}</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 12.5mm 10.5mm 13.5mm 10.5mm;
    @top-left {{ content: "{top_header}"; font-family: 'Segoe UI', Arial, sans-serif; font-size: 6.5pt; color: #64748B; border-bottom: 0.5pt solid #CBD5E1; padding-bottom: 2.5pt; width: 100%; }}
    @bottom-left {{ content: "{bot_left}"; font-family: 'Segoe UI', Arial, sans-serif; font-size: 6.5pt; color: #64748B; border-top: 0.5pt solid #CBD5E1; padding-top: 2.5pt; }}
    @bottom-right {{ content: "Page " counter(page) " of " counter(pages); font-family: 'Segoe UI', Arial, sans-serif; font-size: 6.7pt; font-weight: 700; color: #1B365D; border-top: 0.5pt solid #CBD5E1; padding-top: 2.5pt; }}
  }}
  @page :first {{
    margin: 11mm;
    @top-left {{ content: none; border: none; }}
  }}
  :root {{ --navy:#1B365D; --slate:#2C5282; --teal:#0F766E; --bdr:#CBD5E1; --green:#ECFDF5; --green-tx:#166534; --amber:#FEF3C7; --amber-tx:#92400E; --red:#FEE2E2; --red-tx:#991B1B; }}
  * {{ box-sizing: border-box; -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }}
  body {{ font-family: 'Segoe UI', Arial, Helvetica, sans-serif; font-size: 7.7pt; line-height: 1.33; color: #0F172A; margin: 0; padding: 0; }}
  .firm-strip {{ display: flex; justify-content: space-between; align-items: center; padding: 5px 10px; margin-bottom: 6px; border-bottom: 1.5pt solid #D4A843; background: #F8FAFC; font-size: 7.7pt; color: var(--navy); border-radius: 4px; }}
  .fs-sub {{ color: #475569; font-weight: 400; font-size: 7.1pt; }}
  .wp-chip {{ background: #EBF1F6; color: var(--navy); font-weight: 700; padding: 2px 7px; border-radius: 4px; font-size: 6.9pt; }}
  .cover-band {{ background: linear-gradient(135deg, #1B365D 0%, #2C5282 100%); color: #fff; padding: 20px 24px; border-radius: 7px; margin-bottom: 11px; }}
  .cover-tag {{ font-size: 7.2pt; letter-spacing: 1.2px; text-transform: uppercase; opacity: .9; font-weight: 700; margin-bottom: 5px; }}
  .cover-band h1 {{ margin: 0 0 6px; font-size: 18.5pt; line-height: 1.18; font-weight: 800; }}
  .cover-band p {{ margin: 0; font-size: 8.9pt; opacity: .94; }}
  .meta-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); border: 0.7pt solid var(--bdr); border-radius: 5px; overflow: hidden; margin-bottom: 11px; }}
  .meta-cell {{ padding: 6px 8px; border-right: 0.5pt solid var(--bdr); border-bottom: 0.5pt solid var(--bdr); font-size: 7.3pt; }}
  .meta-cell .k {{ color: #64748B; text-transform: uppercase; font-size: 6.2pt; font-weight: 700; letter-spacing: .35px; display: block; margin-bottom: 1px; }}
  .meta-cell .v {{ color: #0F172A; font-weight: 700; font-size: 7.5pt; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; margin: 9px 0 11px; }}
  .kpi {{ background: #EFF6FF; border: 0.7pt solid #BFDBFE; border-top: 2.5pt solid var(--navy); border-radius: 4px; padding: 7px 8px; text-align: center; }}
  .kpi .lbl {{ font-size: 6.1pt; font-weight: 700; color: var(--slate); text-transform: uppercase; letter-spacing: .3px; }}
  .kpi .val {{ font-size: 11.4pt; font-weight: 800; color: var(--navy); margin-top: 2px; font-variant-numeric: tabular-nums; }}
  .kpi .sub {{ font-size: 6.1pt; color: #475569; margin-top: 1px; }}
  .box {{ border-radius: 5px; padding: 5px 8.5px; margin: 4px 0; font-size: 7.05pt; break-inside: avoid; }}
  .box-ok {{ background: var(--green); border-left: 3.5pt solid #16A34A; color: var(--green-tx); }}
  .box-warn {{ background: var(--amber); border-left: 3.5pt solid #D97706; color: var(--amber-tx); }}
  .box-red {{ background: var(--red); border-left: 3.5pt solid #B91C1C; color: var(--red-tx); }}
  .box-info {{ background: #F1F5F9; border-left: 3.5pt solid var(--slate); color: #1E293B; }}
  h2 {{ font-size: 10.3pt; color: var(--navy); border-bottom: 1.4pt solid var(--navy); padding: 0 0 2px; margin: 9px 0 5px; break-after: avoid; }}
  h2 .sec-num {{ background: var(--navy); color: #fff; font-size: 7.2pt; padding: 1.4px 5.2px; border-radius: 3px; margin-right: 6px; vertical-align: 1px; }}
  h3 {{ font-size: 8.1pt; color: var(--slate); margin: 7px 0 3px; break-after: avoid; text-transform: uppercase; letter-spacing: .25px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 2.5px 0 6px; font-size: 6.7pt; }}
  thead {{ display: table-header-group; }}
  tr {{ break-inside: avoid; }}
  th {{ background: var(--navy); color: #fff; padding: 3px 3.8px; text-align: left; font-weight: 700; border: 0.4pt solid #94A3B8; font-size: 6.3pt; }}
  th.grp {{ background: var(--slate); text-align: center; }}
  th.sub {{ background: var(--teal); }}
  td {{ padding: 2.4px 3.8px; border: 0.35pt solid #CBD5E1; vertical-align: top; }}
  tbody tr:nth-child(even) td {{ background: #F8FAFC; }}
  tr.held td {{ background: #ECFDF5 !important; font-weight: 600; }}
  tr.warnrow td {{ background: #FEF3C7 !important; }}
  tr.tot td {{ background: #DBEAFE !important; font-weight: 800; border-top: 1.2pt solid var(--navy); border-bottom: 1.2pt solid var(--navy); }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .ctr {{ text-align: center; white-space: nowrap; }}
  .tiny {{ font-size: 5.75pt; color: #334155; }}
  .compact td, .compact th {{ padding: 1.1px 2.7px; font-size: 5.72pt; line-height: 1.16; }}
  .tight td, .tight th {{ padding: 1.55px 2.8px; font-size: 5.85pt; line-height: 1.18; }}
  .ledger-tbl td, .ledger-tbl th {{ padding: 1.05px 2.5px; font-size: 5.45pt; line-height: 1.14; }}
  .sbi-tbl td, .sbi-tbl th {{ padding: 1.45px 2.4px; font-size: 5.35pt; line-height: 1.18; white-space: nowrap; }}
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }}
  .toc {{ columns: 2; column-gap: 16px; font-size: 7.4pt; padding: 8px 12px; background: #F8FAFC; border: 0.6pt solid var(--bdr); border-radius: 5px; margin: 8px 0; }}
  .toc div {{ padding: 1.9px 0; border-bottom: 0.3pt dotted #CBD5E1; break-inside: avoid; }}
  .pb {{ page-break-before: always; }}
  .sign-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 9px; margin-top: 9px; break-inside: avoid; }}
  .sign-box {{ border: 0.7pt solid #94A3B8; border-radius: 4px; padding: 6.5px 9px; height: 62px; font-size: 6.8pt; display: flex; flex-direction: column; justify-content: space-between; }}
  .formula {{ background: #EFF6FF; border: 0.6pt solid #93C5FD; border-radius: 4px; padding: 5px 10px; font-family: 'Cambria Math', Georgia, serif; font-size: 8.3pt; text-align: center; color: #1E3A8A; margin: 4px 0; break-inside: avoid; }}
  .chk-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 3px 12px; font-size: 6.8pt; margin: 4px 0 0; padding-left: 14px; }}
  .pill {{ display: inline-block; padding: 0.5px 5px; border-radius: 8px; font-size: 5.8pt; font-weight: 700; text-transform: uppercase; }}
  .p-ok {{ background: #DCFCE7; color: #166534; }}
  .p-warn {{ background: #FEF3C7; color: #92400E; }}
  .p-red {{ background: #FEE2E2; color: #991B1B; }}
  a {{ color: #1D4ED8; text-decoration: none; }}
</style>
</head>
<body>

<!-- PAGE 1: COVER & EXECUTIVE SUMMARY -->
{_render_firm_strip(branding, cf)}
<div class="cover-band">
  <div class="cover-tag">Statutory Tax Compliance &amp; Audit Working Paper &nbsp;·&nbsp; India (ITR-3)</div>
  <h1>Foreign Assets &amp; Foreign Income Reporting<br>{_e(ent.issuer_name)} ({_e(ent.exchange)}: {_e(ent.ticker)}) &nbsp;|&nbsp; {_e(ent.custodian_name)}</h1>
  <p>{_e(cf.client_label)} ({_e(cf.client_id)}) &nbsp;·&nbsp; Deterministic Decimal Reconciliation, SBI TTBR Verification &amp; Audit Trail &nbsp;·&nbsp; <strong>Assessment Year {_e(cf.assessment_year)}</strong></p>
</div>

<div class="meta-grid">
  <div class="meta-cell"><span class="k">Assessee Status</span><span class="v">{_e(cf.residential_status)} ({_e(cf.tax_regime)} Regime)</span></div>
  <div class="meta-cell"><span class="k">WP Ref / Status</span><span class="v">{_e(wp_disp)} · {_e(cf.status.value)} v{cf.version}</span></div>
  <div class="meta-cell"><span class="k">FY / Assessment Year</span><span class="v">AY {_e(cf.assessment_year)} ({_e(rules.fy_start.strftime('%d-%b-%y'))}–{_e(rules.fy_end.strftime('%d-%b-%y'))})</span></div>
  <div class="meta-cell"><span class="k">Schedule FA Period</span><span class="v">CY {_e(rules.cy_start.year)} (01-Jan to 31-Dec)</span></div>
  <div class="meta-cell"><span class="k">Issuer (Table A3)</span><span class="v">{_e(ent.issuer_name)} ({_e(ent.issuer_country)})</span></div>
  <div class="meta-cell"><span class="k">Custodian (Table A2)</span><span class="v">{_e(ent.custodian_name)} ({_e(ent.custodian_country)})</span></div>
  <div class="meta-cell"><span class="k">Account / Open Date</span><span class="v">{_e(ent.account_number)} ({_e(ent.account_open_date.strftime('%d-%b-%Y'))})</span></div>
  <div class="meta-cell"><span class="k">Currency / Governing Act</span><span class="v">{_e(ccy)} · {_e(cf.governing_act)}</span></div>
</div>

<div class="box {'box-ok' if recon.all_passed else 'box-red'}">
  <strong>AUDIT STATUS &amp; RECONCILIATION OPINION:</strong>
  {'ALL blocking reconciliation gates (G1–G5) PASSED with 100% deterministic Decimal precision — zero estimates.' if recon.all_passed else 'WARNING: One or more blocking gates FAILED — do NOT file until resolved.'}
  Statement period: <strong>{_e(cf.data.controls.statement_start.strftime('%d-%b-%Y'))} to {_e(cf.data.controls.statement_end.strftime('%d-%b-%Y'))}</strong>. Verified <strong>{len(comp.sbi_used)}</strong> unique SBI TTBR dates on the official ₹10–20 Lakhs reference page.
</div>

<div class="kpi-grid">
  <div class="kpi"><div class="lbl">Sold Units (CY {_e(rules.cy_start.year)})</div><div class="val">{comp.sold_units:.6f}</div><div class="sub">BV {_e(ccy)} {comp.sold_bv_ccy:,.2f}</div></div>
  <div class="kpi"><div class="lbl">Held Units (31-Dec)</div><div class="val">{comp.held_units:.6f}</div><div class="sub">Cost {_e(ccy)} {comp.held_bv_ccy:,.2f}</div></div>
  <div class="kpi"><div class="lbl">Table A3 Initial / Peak</div><div class="val">{_inr(comp.a3_init_inr, 0)}</div><div class="sub">Peak Winman: {_inr(peak_win_sum, 0)} ({len(comp.a3_grouped)} rows)</div></div>
  <div class="kpi"><div class="lbl">A3 + A2 Closing (₹)</div><div class="val">{_inr(comp.a3_close_inr + comp.a2.closing_cash_inr, 0)}</div><div class="sub">A3 {_inr(comp.a3_close_inr, 0)} + A2 {_inr(comp.a2.closing_cash_inr, 0)}</div></div>
  <div class="kpi"><div class="lbl">CY Gross Dividends</div><div class="val">{_inr(comp.a3_div_inr, 0)}</div><div class="sub">{_e(ccy)} {comp.a2.cy_gross_div_ccy:.2f} (Sch FA)</div></div>
  <div class="kpi"><div class="lbl">FY Sch OS Dividend</div><div class="val">{_inr(comp.fy_os_gross_inr, 0)}</div><div class="sub">WHT {_inr(comp.fy_os_wht_inr, 0)} · FTC {_inr(comp.ftc_relief_inr, 0)}</div></div>
  <div class="kpi"><div class="lbl">FY LTCG (12.5%)</div><div class="val">{_inr(comp.ltcg_gain_inr, 0)}</div><div class="sub">{comp.ltcg_lots_count} lots (&gt;24m) · Base {_inr(ltcg_base_tax, 0)}</div></div>
  <div class="kpi"><div class="lbl">FY STCG (Slab Rate)</div><div class="val">{_inr(comp.stcg_gain_inr, 0)}</div><div class="sub">{comp.stcg_lots_count} lots (&le;24m) · Total CG {_inr(comp.ltcg_gain_inr + comp.stcg_gain_inr, 0)}</div></div>
</div>

{deadline_box}

<h3>Contents of This Working Paper</h3>
<div class="toc">
  {'<div><strong>Section 1</strong> — Statutory &amp; Legal Framework (Act, Rules &amp; DTAA)</div><div><strong>Section 2</strong> — Standard Operating Procedure (8-Step Methodology)</div>' if branding.include_legal_sop else ''}
  <div><strong>Section 3</strong> — 5 Hard Reconciliation Gates &amp; FX Cross-Walk</div>
  <div><strong>Section 4A</strong> — Schedule FA Table A2 &amp; Complete CY Cash Ledger</div>
  <div><strong>Section 4B</strong> — Schedule FA Table A3 (All {len(comp.a3_grouped)} Rows — Exact + Utility)</div>
  <div><strong>Section 4C–4F</strong> — Sch OS, CG, FSI/TR/Form 67 &amp; Dividend Matrix</div>
  <div><strong>Section 5</strong> — Winman CA-ERP Entry Record &amp; Alert Resolution</div>
  <div><strong>Section 6</strong> — Prior Years, FAST-DS 2026, Notes &amp; Checklist</div>
  <div><strong>Appendix A</strong> — Complete {len(comp.sbi_used)}-Date SBI Forex Card Audit Trail</div>
  <div><strong>Appendix B</strong> — Audit Trail, Companion Excel &amp; Sign-Off Block</div>
</div>

<div class="box box-info">
  <strong>CORE REVIEW CONCLUSIONS FOR ANY ASSESSING OFFICER / PARTNER:</strong>
  <ol style="margin:3px 0 0 15px; padding:0;">
    <li><strong>Currency:</strong> Converted <strong>{_e(ccy)} &rarr; INR</strong> strictly using the statement/trading quote currency (never inferred from country).</li>
    <li><strong>Treaty Country:</strong> <strong>{_e(ent.issuer_country)}</strong> ({_e(dtaa.country_label)} — {_e(dtaa.div_article)} / {_e(dtaa.cg_article)}).</li>
    <li><strong>Holding-Period Jurisdiction:</strong> <strong>Indian law ONLY</strong> (&gt; 24 calendar months for foreign shares; US 1-year rule does not apply).</li>
    <li><strong>Dual FX Methodology:</strong> Exact-date SBI TTBR for Schedule FA; Rule 115 preceding month-end for CG/OS/FSI (cross-schedule sale diff = <strong>{_inr(fx_bridge)}</strong>).</li>
  </ol>
</div>

<!-- NATURAL FLOW: SEC 1 (full) + SEC 2 + SEC 3 -->
<div class="pb"></div>
{legal_sop_html}

<h2 style="margin-top:9px"><span class="sec-num">SECTION 3</span>5 Hard Reconciliation Gates &amp; Verification Summary</h2>
<table class="compact">
  <thead><tr><th class="ctr" style="width:12%">Gate</th><th style="width:31%">Check</th><th class="ctr" style="width:7%">Status</th><th class="num" style="width:16%">Expected</th><th class="num" style="width:16%">Actual</th><th style="width:18%">Difference</th></tr></thead>
  <tbody>{gate_rows}</tbody>
</table>
<div class="box box-info">
  <strong>Cross-Schedule FX Reconciliation:</strong> Table A3 Sale Proceeds (<strong>{_inr(comp.a3_sale_inr)}</strong>, exact settlement-date SBI TTBR) &minus; Schedule CG FVC (<strong>{_inr(comp.ltcg_fvc_inr + comp.stcg_fvc_inr)}</strong>, Rule 115 preceding month-end) = <strong>{_inr(fx_bridge)}</strong>. Purely statutory FX methodology — NOT a data variance.
</div>
{f'<div class="box box-warn"><strong>OHLC Review Notices ({len(comp.warnings)}):</strong> ' + ' &nbsp;|&nbsp; '.join(_e(w) for w in comp.warnings) + '</div>' if comp.warnings else ''}

<!-- TABLE A2 (own crisp page) -->
<h2 class="pb"><span class="sec-num">SECTION 4A</span>Schedule FA — Table A2 ({_e(ent.custodian_name)}) &amp; CY {_e(rules.cy_start.year)} Cash Ledger</h2>
<table class="compact">
  <thead><tr><th>#</th><th>Country</th><th>Institution</th><th>Address</th><th>Zip</th><th>Type</th><th>Account No.</th><th>Open</th><th class="num">Peak (₹)</th><th class="num">Close (₹)</th><th class="num">Gross (₹)</th><th>Nature</th></tr></thead>
  <tbody>
    <tr><td class="ctr">1</td><td>{_e(ent.custodian_country)}</td><td>{_e(ent.custodian_name)}</td><td>{_e(ent.custodian_address)}</td><td>{_e(ent.custodian_zip)}</td><td>{_e(ent.account_type)}</td><td>{_e(ent.account_number)}</td><td>{_e(ent.account_open_date.strftime('%d-%b-%y'))}</td><td class="num"><strong>{int(r0(comp.a2.peak_cash_incl_wire_inr)):,}</strong></td><td class="num"><strong>{int(r0(comp.a2.closing_cash_inr)):,}</strong></td><td class="num"><strong>{int(r0(comp.a2.cy_gross_div_inr)):,}</strong></td><td>Dividend</td></tr>
    <tr><td class="ctr">2</td><td>{_e(ent.custodian_country)}</td><td>{_e(ent.custodian_name)}</td><td>{_e(ent.custodian_address)}</td><td>{_e(ent.custodian_zip)}</td><td>{_e(ent.account_type)}</td><td>{_e(ent.account_number)}</td><td>{_e(ent.account_open_date.strftime('%d-%b-%y'))}</td><td class="num">0*</td><td class="num">0*</td><td class="num"><strong>{int(r0(comp.a2.cy_sale_proceeds_inr)):,}</strong></td><td>Sale Proceeds</td></tr>
  </tbody>
</table>
<p class="tiny" style="margin:2px 0 4px;">*Putting 0/0 on Row 2 prevents visual double-count (repeat {int(r0(comp.a2.peak_cash_incl_wire_inr)):,} / {int(r0(comp.a2.closing_cash_inr)):,} if utility validation objects). Cash-only peak excl. sale/wire pass-through: <strong>{_e(ccy)} {comp.a2.peak_cash_excl_wire_ccy:,.2f}</strong> on {_e(comp.a2.peak_cash_excl_wire_date.strftime('%d-%b-%Y'))} ({_inr(comp.a2.peak_cash_excl_wire_inr)}). Combined A2 + A3 closing: <strong>{_inr(comp.a2.closing_cash_inr + comp.a3_close_inr)}</strong>.</p>
<div class="two-col">
  <table class="ledger-tbl"><thead><tr><th>Date</th><th>Event</th><th class="num">Flow</th><th class="num">Run</th><th class="num">SBI</th><th class="num">₹</th></tr></thead><tbody>{a2_left}</tbody></table>
  <table class="ledger-tbl"><thead><tr><th>Date</th><th>Event</th><th class="num">Flow</th><th class="num">Run</th><th class="num">SBI</th><th class="num">₹</th></tr></thead><tbody>{a2_right}</tbody></table>
</div>

<!-- TABLE A3 (own wide page) -->
<h2 class="pb"><span class="sec-num">SECTION 4B</span>Schedule FA — Table A3 (All {len(comp.a3_grouped)} Rows / {len(comp.a3_lots)} Lots)</h2>
<p class="tiny" style="margin:1px 0 4px;">Common entity columns: <strong>{_e(ent.issuer_country)}</strong> | <strong>{_e(ent.issuer_name)}</strong> | <code>{_e(ent.issuer_address)}</code> | <code>{_e(ent.issuer_zip)}</code> | {_e(ent.issuer_nature)}. Green rows = Unsold Held on 31-Dec-{_e(rules.cy_start.year)}.</p>
<table class="tight">
  <thead>
    <tr>
      <th rowspan="2" class="ctr">#</th><th rowspan="2">Acq. Date</th><th rowspan="2" class="ctr">Status</th><th rowspan="2" class="num">Units</th>
      <th colspan="5" class="grp">Exact Decimal Totals (₹ — Excel Tab 2)</th>
      <th colspan="5" class="grp sub">Whole-Rupee Utility Entries (₹ — Winman)</th>
    </tr>
    <tr>
      <th class="num">Initial</th><th class="num">Peak</th><th class="num">Closing</th><th class="num">Div</th><th class="num">Sale</th>
      <th class="num">Initial</th><th class="num">Peak</th><th class="num">Closing</th><th class="num">Div</th><th class="num">Sale</th>
    </tr>
  </thead>
  <tbody>
    {''.join(a3_rows)}
    <tr class="tot">
      <td colspan="3">TOTAL ({len(comp.a3_lots)} lots / {len(comp.a3_grouped)} rows)</td><td class="num">{comp.sold_units + comp.held_units:.6f}</td>
      <td class="num">{comp.a3_init_inr:,.2f}</td><td class="num">{comp.a3_peak_inr:,.2f}</td><td class="num">{comp.a3_close_inr:,.2f}</td><td class="num">{comp.a3_div_inr:,.2f}</td><td class="num">{comp.a3_sale_inr:,.2f}</td>
      <td class="num">{rn_i:,}</td><td class="num">{rn_p:,}</td><td class="num">{rn_c:,}</td><td class="num">{rn_d:,}</td><td class="num">{rn_s:,}</td>
    </tr>
  </tbody>
</table>
<p class="tiny"><strong>*</strong> Asterisk marks rows where Winman utility Peak is floored at settlement-date Sale Proceeds so Peak &ge; Sale (total uplift: {_inr(peak_win_sum - comp.a3_peak_inr)}). Units split: {comp.sold_units:.6f} sold + {comp.held_units:.6f} held = {comp.sold_units + comp.held_units:.6f} total.</p>

<!-- SECTIONS 4C–4F + 5 + 6 (natural flow — ZERO giant gaps!) -->
<h2 class="pb"><span class="sec-num">SECTION 4C</span>Schedule OS — FY Dividends &amp; Quarterly Point 10(i) Breakup (Rule 115)</h2>
<table class="compact">
  <thead><tr><th>Payout</th><th>Ex-Div</th><th>R115 Date</th><th class="num">SBI</th><th class="num">Gross ({_e(ccy)})</th><th class="num">Exact (₹)</th><th class="num">Enter (₹)</th><th>Point 10(i) Bucket</th><th class="num">WHT ({_e(ccy)} / ₹)</th></tr></thead>
  <tbody>
    {fy_div_rows or '<tr><td colspan="9" class="ctr">No FY foreign dividends recorded.</td></tr>'}
    <tr class="tot"><td colspan="4">TOTAL FY SCHEDULE OS</td><td class="num">{comp.fy_os_gross_ccy:.2f}</td><td class="num">{comp.fy_os_gross_inr:,.2f}</td><td class="num">{int(r0(comp.fy_os_gross_inr)):,}</td><td colspan="2">WHT: {_e(ccy)} {comp.fy_os_wht_ccy:.2f} / {_inr(comp.fy_os_wht_inr, 0)}</td></tr>
  </tbody>
</table>
<p class="tiny" style="margin:1px 0 4px;"><strong>Point 10(i) Summary:</strong> {q_summary}</p>

<h2><span class="sec-num">SECTION 4D</span>Schedule CG — Capital Gains Summary (Rule 115)</h2>
<table class="compact">
  <thead><tr><th>Class</th><th class="ctr">Lots</th><th>Holding Span</th><th>Tax Treatment</th><th class="num">FVC (₹)</th><th class="num">Cost BV (₹)</th><th class="num">Gain (₹)</th><th class="num">Base Tax</th></tr></thead>
  <tbody>
    <tr class="held"><td><strong>LTCG</strong></td><td class="ctr">{comp.ltcg_lots_count}</td><td>{_e(lt_span)} (&gt;24m)</td><td>s. 112(1)(a) 12.5%, no index.</td><td class="num">{int(r0(comp.ltcg_fvc_inr)):,}</td><td class="num">{int(r0(comp.ltcg_cost_inr)):,}</td><td class="num"><strong>{int(r0(comp.ltcg_gain_inr)):,}</strong></td><td class="num">{_inr(ltcg_base_tax, 0)} + cess</td></tr>
    <tr class="warnrow"><td><strong>STCG</strong></td><td class="ctr">{comp.stcg_lots_count}</td><td>{_e(st_span)} (&le;24m)</td><td>Slab Rate (NOT s. 111A 20%)</td><td class="num">{int(r0(comp.stcg_fvc_inr)):,}</td><td class="num">{int(r0(comp.stcg_cost_inr)):,}</td><td class="num"><strong>{int(r0(comp.stcg_gain_inr)):,}</strong></td><td class="num">Per Slab</td></tr>
    <tr class="tot"><td colspan="4">TOTAL (Exact: {_inr(comp.ltcg_gain_inr + comp.stcg_gain_inr)})</td><td class="num">{int(r0(comp.ltcg_fvc_inr + comp.stcg_fvc_inr)):,}</td><td class="num">{int(r0(comp.ltcg_cost_inr + comp.stcg_cost_inr)):,}</td><td class="num">{int(r0(comp.ltcg_gain_inr + comp.stcg_gain_inr)):,}</td><td>—</td></tr>
  </tbody>
</table>
{f'<p class="tiny" style="margin:1px 0 4px;"><strong>Dynamic Holding-Period Boundary Check:</strong> {boundary_note}</p>' if boundary_note else ''}

<h2><span class="sec-num">SECTION 4E</span>Schedule FSI, Schedule TR &amp; Form 67 — Foreign Tax Credit (Rule 128(5))</h2>
<table class="compact">
  <thead><tr><th>Country</th><th class="num">Income (₹)</th><th class="num">Foreign Tax (₹)</th><th class="num">Tax Payable in India</th><th class="num">Relief Claimed</th><th>Head of Income</th><th>DTAA Article</th><th class="ctr">Sec.</th></tr></thead>
  <tbody>
    <tr><td>{_e(ent.issuer_country)}</td><td class="num"><strong>{int(r0(comp.fy_os_gross_inr)):,}</strong></td><td class="num"><strong>{int(ex_wht_r0):,}</strong></td><td class="num">{_inr(ex_tax_in, 0)} ({ex_rate:.2f}%)</td><td class="num"><strong>{_inr(ex_relief, 0)}</strong></td><td>Other Sources</td><td>{_e(dtaa.div_article)}</td><td class="ctr">90</td></tr>
    <tr><td>{_e(ent.issuer_country)}</td><td class="num">{int(r0(comp.stcg_gain_inr)):,}</td><td class="num">0</td><td class="num">0</td><td class="num">0</td><td>Capital Gains (STCG)</td><td>{_e(dtaa.cg_article)}</td><td class="ctr">90</td></tr>
    <tr><td>{_e(ent.issuer_country)}</td><td class="num">{int(r0(comp.ltcg_gain_inr)):,}</td><td class="num">0</td><td class="num">0</td><td class="num">0</td><td>Capital Gains (LTCG)</td><td>{_e(dtaa.cg_article)}</td><td class="ctr">90</td></tr>
  </tbody>
</table>
<div class="formula">Tax Payable in India &nbsp;=&nbsp; {_inr(comp.fy_os_gross_inr, 0)} &times; ( Total Indian Tax incl. Surcharge &amp; 4% Cess &nbsp;&divide;&nbsp; Total Taxable Income )</div>
<p class="tiny" style="margin:1px 0 4px;"><strong>{_e(ftc_note_lbl)}:</strong> At {ex_rate:.2f}% average rate, Indian tax on dividends = <strong>{_inr(ex_tax_in, 0)}</strong> &rarr; Relief = min({_inr(ex_wht_r0, 0)}, {_inr(ex_tax_in, 0)}) = <strong>{_inr(ex_relief, 0)}</strong> (any excess WHT lapses — no carry-forward). <strong>E-file Form 67 BEFORE submitting ITR JSON.</strong></p>

<h2><span class="sec-num">SECTION 4F</span>Complete Historical Dividend Matrix (All {len(comp.dividends_all)} Payouts)</h2>
<table class="compact">
  <thead><tr><th>Pay Date</th><th>Ex-Div</th><th class="num">Gross</th><th class="num">WHT</th><th class="num">Net</th><th class="num">Exact SBI / FA ₹</th><th class="num">R115 / OS ₹</th><th>Schedule Mapping</th></tr></thead>
  <tbody>{all_div_rows or '<tr><td colspan="8" class="ctr">No dividends in statement.</td></tr>'}</tbody>
</table>

<h2><span class="sec-num">SECTION 5</span>Winman CA-ERP Entry Record &amp; Quirk Notes</h2>
<table class="compact">
  <thead><tr><th style="width:19%">Winman Screen</th><th style="width:42%">Summary of Entries</th><th style="width:39%">Audit Notes</th></tr></thead>
  <tbody>
    <tr><td><strong>CG &rarr; Long Term</strong></td><td><code>Listed securities (except units) - NOT covered u/s 112A</code><br>FVC <strong>{int(r0(comp.ltcg_fvc_inr)):,}</strong> | Cost <strong>{int(r0(comp.ltcg_cost_inr)):,}</strong> | Gain <strong>{int(r0(comp.ltcg_gain_inr)):,}</strong></td><td>Confirm 12.5% rate without indexation &amp; no ₹1.25L exemption; DTAA box unchecked for ROR.</td></tr>
    <tr><td><strong>CG &rarr; Short Term</strong></td><td><code>Listed securities / Units of EOF - NOT covered u/s 111A</code><br>FVC <strong>{int(r0(comp.stcg_fvc_inr)):,}</strong> | Cost <strong>{int(r0(comp.stcg_cost_inr)):,}</strong> | Gain <strong>{int(r0(comp.stcg_gain_inr)):,}</strong></td><td>If Winman flags a 729-day lot as &ldquo;24m = LTCG&rdquo;, click <strong>No</strong> (strictly &lt; 24 calendar months u/s 2(42A)!).</td></tr>
    <tr><td><strong>Schedule FA &rarr; A2</strong></td><td>2 rows: Dividend <strong>{int(r0(comp.a2.cy_gross_div_inr)):,}</strong> &amp; Sale Proceeds <strong>{int(r0(comp.a2.cy_sale_proceeds_inr)):,}</strong></td><td>Peak {int(r0(comp.a2.peak_cash_incl_wire_inr)):,} / Close {int(r0(comp.a2.closing_cash_inr)):,} on Row 1; 0/0 on Row 2 prevents double-count.</td></tr>
    <tr><td><strong>Schedule FA &rarr; A3</strong></td><td>{len(comp.a3_grouped)} grouped rows ({len(comp.a3_lots)} FIFO lots), ASCII address</td><td>1-click copy from ForeignAssetDesk Tab 2 (or Excel Tab 2 Cols A:K).</td></tr>
    <tr><td><strong>Relief u/s 90 / F67</strong></td><td>{_e(ent.issuer_country)} | Income <strong>{int(r0(comp.fy_os_gross_inr)):,}</strong> | WHT <strong>{int(ex_wht_r0):,}</strong> | Relief <strong>{_inr(ex_relief, 0)}</strong></td><td>Submit Form 67 online prior to ITR JSON upload; attach broker statement + WHT certificate.</td></tr>
  </tbody>
</table>

<h2><span class="sec-num">SECTION 6</span>Prior-Year Snapshots, FAST-DS 2026 &amp; Pre-Filing Checklist</h2>
<table class="compact">
  <thead><tr><th>CY End (AY)</th><th class="num">Units Held</th><th class="num">BV ({_e(ccy)})</th><th class="num">Close ({_e(ccy)})</th><th class="num">Sec. ({_e(ccy)})</th><th class="num">Cash ({_e(ccy)})</th><th class="num">Total ({_e(ccy)})</th><th class="num">SBI</th><th class="num">Total (₹)</th><th class="ctr">BMA ₹20L</th></tr></thead>
  <tbody>{prior_rows}</tbody>
</table>
{fastds_html}
{reviewer_notes_html}
<div class="box box-info">
  <strong>FINAL CA PRE-FILING CHECKLIST:</strong>
  <ul class="chk-grid">
    <li>☐ All 5 Reconciliation Gates show <strong>PASS</strong> (0.000000 sh, 0.00 BV/cash)</li>
    <li>☐ <strong>Form 67</strong> filed on e-Filing portal <em>before</em> ITR JSON upload</li>
    <li>☐ Employer match / RSU vest checked vs. <strong>Form 16 Part B (s. 17(2))</strong></li>
    <li>☐ <strong>ASCII addresses</strong> verified (no accented chars in A2 / A3)</li>
    <li>☐ Winman 729-day STCG prompt handled &amp; Tax Computation checked</li>
    <li>☐ Prior-year foreign asset disclosures checked (&le; ₹20L BMA cap / FAST-DS)</li>
  </ul>
</div>

<!-- APPENDIX A: ALL SBI DATES IN 2 SIDE-BY-SIDE TABLES -->
<h2 class="pb"><span class="sec-num">APPENDIX A</span>Complete {len(comp.sbi_used)}-Date Raw SBI Forex Card Audit Trail</h2>
<p class="tiny" style="margin:1px 0 4px;"><strong>Legend:</strong> <code>Y</code> = exact-day SBI card | <code>PW</code> = nearest preceding working day (amber) | <code>P1</code> = Dec-2023+ PDF Page 1 (₹10–20L Ref) | <code>P2</code> = pre-Dec-2023 PDF Page 2 (₹10–20L Ref) | <code>OVR</code> = manual branch override.</p>
<div class="two-col">
  <table class="sbi-tbl"><thead><tr><th>Req.</th><th>Used</th><th class="ctr">Ex</th><th class="num">TT Buy</th><th class="ctr">Pg</th><th>PDF</th></tr></thead><tbody>{sbi_left}</tbody></table>
  <table class="sbi-tbl"><thead><tr><th>Req.</th><th>Used</th><th class="ctr">Ex</th><th class="num">TT Buy</th><th class="ctr">Pg</th><th>PDF</th></tr></thead><tbody>{sbi_right}</tbody></table>
</div>

<!-- APPENDIX B: AUDIT TRAIL & 3-BOX SIGN-OFF -->
<h2 style="margin-top:8px"><span class="sec-num">APPENDIX B</span>Audit Log, Companion Workbook &amp; Partner Sign-Off</h2>
<table class="compact">
  <thead><tr><th>Timestamp</th><th>Action</th><th>Actor</th><th>Reason / Note</th></tr></thead>
  <tbody>{audit_rows}</tbody>
</table>
<p class="tiny" style="margin:2px 0 4px;"><strong>Source File:</strong> {_e(cf.source_filename or 'N/A')} &nbsp;|&nbsp; <strong>SHA-256:</strong> <code>{_e(cf.source_sha256[:32] + '...' if cf.source_sha256 else 'N/A')}</code> &nbsp;|&nbsp; Companion 9-tab live-formula Excel workbook stored in <code>AY_{_e(cf.assessment_year)}/exports/</code>.</p>
<div class="sign-grid">
  <div class="sign-box"><div><strong>Prepared By</strong><br>{_e(cf.prepared_by or '—')}</div><div>Sign / Date: _______________</div></div>
  <div class="sign-box"><div><strong>Reviewed By</strong><br>{_e(cf.reviewed_by or '—')}</div><div>Sign / Date: _______________</div></div>
  <div class="sign-box"><div><strong>{partner_hdr}</strong></div><div>{_e(udin_line) if udin_line else 'Partner Sign / Stamp'}</div></div>
</div>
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
    sbi_store: Optional[SBIRateStore] = None,
    ohlc_store: Optional[MarketOHLCStore] = None,
    prior_snapshots: Optional[list[PriorYearSnapshot]] = None,
) -> Path:
    out_pdf = Path(out_pdf)
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    html_path = out_pdf.with_suffix(".html")
    html_str = render_audit_html(
        cf,
        comp,
        recon,
        fastds,
        branding,
        sbi_store=sbi_store,
        ohlc_store=ohlc_store,
        prior_snapshots=prior_snapshots,
    )
    html_path.write_text(html_str, encoding="utf-8")

    browser = _find_browser()
    if not browser:
        raise RuntimeError(
            "No headless Chrome or Edge browser found to render PDF. Download the HTML working paper instead."
        )
    with tempfile.TemporaryDirectory(prefix="fad_chrome_") as profile_dir:
        cmd = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-extensions",
            "--disable-crash-reporter",
            "--no-first-run",
            "--no-pdf-header-footer",
            f"--user-data-dir={profile_dir}",
            f"--print-to-pdf={str(out_pdf)}",
            html_path.as_uri(),
        ]
        res = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=45,
        )
    if not out_pdf.exists() or out_pdf.stat().st_size == 0:
        raise RuntimeError(f"Headless PDF render failed (exit {res.returncode}).")
    return out_pdf
