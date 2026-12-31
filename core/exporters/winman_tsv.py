"""1-Click 'Copy for Winman' TSV Generators (exact screenshot column order).

Matches the exact ITR-3 Winman utility grid columns for:
- Schedule FA Table A3 (11 columns, ASCII-safe, rounded integer INR)
- Schedule FA Table A2 (12 columns, 2-row Dividend + Sale Proceeds split)
- Schedule CG summary (LTCG + STCG blocks with holding-period check note)
- Schedule OS / Relief u/s 90 / Form 67 row
"""
from __future__ import annotations

from decimal import Decimal

from core.itr3_engine import ITR3Computation
from core.ledger import r0
from core.schema import CaseFile


def _ascii(s: str) -> str:
    """Replaces common accented characters so older ITR utilities never choke."""
    repl = {
        "é": "e", "è": "e", "ê": "e", "ë": "e",
        "É": "E", "à": "a", "â": "a", "ô": "o",
        "û": "u", "ç": "c", "–": "-", "—": "-",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    return s.replace("\t", " ").replace("\n", " ").strip()


def _fmt_date(d) -> str:
    return d.strftime("%d-%b-%Y")


def build_winman_a3_tsv(
    cf: CaseFile,
    comp: ITR3Computation,
    include_header: bool = False,
    use_winman_peak_floor: bool = True,
) -> str:
    ent = cf.data.entity
    lines: list[str] = []
    if include_header:
        lines.append(
            "\t".join([
                "Country Name",
                "Name",
                "Address",
                "Zip code",
                "Nature",
                "Date of acquiring interest",
                "Initial value (Rs.)",
                "Peak value (Rs.)",
                "Closing value (Rs.)",
                "Gross Income received",
                "Proceeds from Sale/Redemption",
            ])
        )
    for g in comp.a3_grouped:
        pk = g.peak_inr_winman if use_winman_peak_floor else g.peak_inr
        lines.append(
            "\t".join([
                _ascii(ent.issuer_country),
                _ascii(ent.issuer_name),
                _ascii(ent.issuer_address),
                _ascii(ent.issuer_zip),
                _ascii(ent.issuer_nature),
                _fmt_date(g.acq_date),
                str(int(r0(g.init_inr))),
                str(int(r0(pk))),
                str(int(r0(g.closing_inr))),
                str(int(r0(g.div_inr))),
                str(int(r0(g.sale_inr))),
            ])
        )
    return "\n".join(lines)


def build_winman_a2_tsv(
    cf: CaseFile,
    comp: ITR3Computation,
    include_header: bool = False,
    use_peak_incl_wire: bool = True,
) -> str:
    ent = cf.data.entity
    peak_inr = (
        comp.a2.peak_cash_incl_wire_inr
        if use_peak_incl_wire
        else comp.a2.peak_cash_excl_wire_inr
    )
    lines: list[str] = []
    if include_header:
        lines.append(
            "\t".join([
                "Country Name",
                "Name",
                "Address",
                "Zip code",
                "Account Type",
                "Account Number",
                "Ownership",
                "A/c opening date",
                "Peak Balance (Rs.)",
                "Closing balance (Rs.)",
                "Gross Income received",
                "Nature of Income",
            ])
        )
    base = [
        _ascii(ent.custodian_country),
        _ascii(ent.custodian_name),
        _ascii(ent.custodian_address),
        _ascii(ent.custodian_zip),
        _ascii(ent.account_type),
        _ascii(ent.account_number),
        _ascii(ent.ownership),
        _fmt_date(ent.account_open_date),
    ]
    lines.append(
        "\t".join(
            base + [
                str(int(r0(peak_inr))),
                str(int(r0(comp.a2.closing_cash_inr))),
                str(int(r0(comp.a2.cy_gross_div_inr))),
                "Dividend",
            ]
        )
    )
    if comp.a2.cy_sale_proceeds_inr > 0:
        lines.append(
            "\t".join(
                base + ["0", "0", str(int(r0(comp.a2.cy_sale_proceeds_inr))), "Proceeds from sale/redemption"]
            )
        )
    return "\n".join(lines)


def build_winman_cg_summary(comp: ITR3Computation) -> dict:
    lt = [x for x in comp.cg_lots if x.classification == "LTCG"]
    st = [x for x in comp.cg_lots if x.classification == "STCG"]
    return {
        "ltcg": {
            "winman_path": "Shares / Debentures / Units / Bonds -> Listed securities (except units) - NOT covered u/s 112A",
            "lots": len(lt),
            "earliest_acq_date": _fmt_date(min(x.acq_date for x in lt)) if lt else "",
            "transfer_date": _fmt_date(max(x.sale_date for x in lt)) if lt else "",
            "sale_consideration": int(r0(comp.ltcg_fvc_inr)),
            "cost_of_acquisition": int(r0(comp.ltcg_cost_inr)),
            "gain": int(r0(comp.ltcg_fvc_inr)) - int(r0(comp.ltcg_cost_inr)),
        },
        "stcg": {
            "winman_path": "Shares / Debentures / Units / Bonds -> Listed securities / Units of EOF - NOT covered u/s 111A",
            "lots": len(st),
            "earliest_acq_date": _fmt_date(min(x.acq_date for x in st)) if st else "",
            "transfer_date": _fmt_date(max(x.sale_date for x in st)) if st else "",
            "sale_consideration": int(r0(comp.stcg_fvc_inr)),
            "cost_of_acquisition": int(r0(comp.stcg_cost_inr)),
            "gain": int(r0(comp.stcg_fvc_inr)) - int(r0(comp.stcg_cost_inr)),
            "warning": (
                "If Winman pops a '24 months = LTCG' alert on 15-Jun-2023 -> 13-Jun-2025 (729 days), "
                "click NO and keep in STCG — strictly < 24 calendar months under s. 2(42A)!"
            )
            if any(x.holding_days in (729, 730, 731) for x in st)
            else "",
        },
    }


def build_winman_ftc_tsv(cf: CaseFile, comp: ITR3Computation, include_header: bool = False) -> str:
    ent = cf.data.entity
    lines: list[str] = []
    if include_header:
        lines.append(
            "\t".join([
                "Country Name",
                "Income",
                "Tax paid outside India",
                "Tax payable in India",
                "Relief claimed",
                "Taxpayer Identification No.",
                "Heads of income",
                "Article of DTAA",
                "Section of relief",
            ])
        )
    tax_in = str(int(comp.ftc_tax_payable_india_inr)) if comp.ftc_tax_payable_india_inr is not None else ""
    rel = str(int(comp.ftc_relief_inr)) if comp.ftc_relief_inr is not None else ""
    lines.append(
        "\t".join([
            _ascii(ent.issuer_country),
            str(int(r0(comp.fy_os_gross_inr))),
            str(int(r0(comp.fy_os_wht_inr))),
            tax_in,
            rel,
            "PAN / Tax ID",
            "Other Sources",
            "Article 10" if ent.issuer_country.lower() == "canada" else "Article 10 / 11",
            "90",
        ])
    )
    return "\n".join(lines)


def build_all_winman_packs(cf: CaseFile, comp: ITR3Computation) -> dict:
    return {
        "a3_tsv": build_winman_a3_tsv(cf, comp, include_header=False, use_winman_peak_floor=cf.use_exact_peak_floor_sale),
        "a3_tsv_with_header": build_winman_a3_tsv(cf, comp, include_header=True, use_winman_peak_floor=cf.use_exact_peak_floor_sale),
        "a2_tsv": build_winman_a2_tsv(cf, comp, include_header=False, use_peak_incl_wire=True),
        "a2_tsv_excl_wire": build_winman_a2_tsv(cf, comp, include_header=False, use_peak_incl_wire=False),
        "cg_summary": build_winman_cg_summary(comp),
        "ftc_tsv": build_winman_ftc_tsv(cf, comp, include_header=False),
    }
