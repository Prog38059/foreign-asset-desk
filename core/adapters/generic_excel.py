"""Adapter 2: Generic Multi-Purpose Excel Template generator & parser.

100% isolated from Adapter 1 (solium_ms_pdf.py). Supports walk-in clients
from any broker (Fidelity, Schwab, E*TRADE, IBKR, Vested, INDmoney, etc.):
- ESPP, RSU (FMV-on-vest cost basis), DRIP, Stock Splits, Dividends, WHT,
  Sales, Wires, Fees, and multi-currency (USD / CAD / GBP / EUR / SGD).
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path
from typing import Optional

import openpyxl
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from core.schema import (
    CanonicalCaseData,
    CanonicalTransaction,
    Currency,
    EntityProfile,
    PlanBucket,
    StatementControlTotals,
    TxType,
)

TX_HEADERS = [
    "tx_id",
    "tx_date (YYYY-MM-DD)",
    "trade_date (YYYY-MM-DD)",
    "tx_type",
    "plan_bucket",
    "units",
    "unit_price",
    "cash_amount (signed)",
    "book_value (BV/FMV/Proceeds)",
    "ex_div_date (YYYY-MM-DD)",
    "reference",
    "notes",
]

ENTITY_FIELDS = [
    ("issuer_name", "CGI Inc."),
    ("issuer_country", "Canada"),
    ("issuer_address", "1350 Rene-Levesque Blvd West, 25th Floor, Montreal, Quebec"),
    ("issuer_zip", "H3G 1T4"),
    ("issuer_nature", "Corporation"),
    ("ticker", "GIB"),
    ("isin", ""),
    ("exchange", "NYSE"),
    ("is_indian_recognized_exchange", "NO"),
    ("custodian_name", "Solium Capital ULC"),
    ("custodian_country", "Canada"),
    ("custodian_address", "Suite 1500, 600 - 3rd Avenue S.W., Calgary, Alberta"),
    ("custodian_zip", "T2P0G5"),
    ("account_type", "Custodial A/c"),
    ("account_number", "DEMO-0001-FC"),
    ("ownership", "Owner"),
    ("account_open_date", "2022-06-13"),
    ("quote_currency", "USD"),
    ("statement_start", "2022-09-01"),
    ("statement_end", "2026-03-31"),
    ("closing_cash", "0.00"),
    ("sold_proceeds_total", ""),
]


def _to_date(v) -> Optional[dt.date]:
    if v is None or str(v).strip() == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Invalid date format '{s}' (use YYYY-MM-DD)")


def generate_generic_template(
    out_path: Path,
    sample_data: Optional[CanonicalCaseData] = None,
) -> Path:
    """Writes a clean, dropdown-validated Generic Excel input template."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()

    hdr_fill = PatternFill("solid", fgColor="1B365D")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")

    # Sheet 1: Entity_Info
    ws_e = wb.active
    ws_e.title = "Entity_Info"
    ws_e.append(["Field", "Value", "Instruction"])
    for c in range(1, 4):
        ws_e.cell(1, c).fill = hdr_fill
        ws_e.cell(1, c).font = hdr_font

    overrides = {}
    if sample_data:
        ent = sample_data.entity
        overrides = {
            "issuer_name": ent.issuer_name,
            "issuer_country": ent.issuer_country,
            "issuer_address": ent.issuer_address,
            "issuer_zip": ent.issuer_zip,
            "issuer_nature": ent.issuer_nature,
            "ticker": ent.ticker,
            "isin": ent.isin,
            "exchange": ent.exchange,
            "is_indian_recognized_exchange": "YES" if ent.is_indian_recognized_exchange else "NO",
            "custodian_name": ent.custodian_name,
            "custodian_country": ent.custodian_country,
            "custodian_address": ent.custodian_address,
            "custodian_zip": ent.custodian_zip,
            "account_type": ent.account_type,
            "account_number": ent.account_number,
            "ownership": ent.ownership,
            "account_open_date": ent.account_open_date.isoformat(),
            "quote_currency": ent.quote_currency.value,
            "statement_start": sample_data.controls.statement_start.isoformat(),
            "statement_end": sample_data.controls.statement_end.isoformat(),
            "closing_cash": str(sample_data.controls.closing_cash),
            "sold_proceeds_total": (
                str(sample_data.controls.sold_proceeds_total)
                if sample_data.controls.sold_proceeds_total is not None
                else ""
            ),
        }

    for k, default_v in ENTITY_FIELDS:
        val = overrides.get(k, "" if sample_data is None else default_v)
        ws_e.append([k, val, "ASCII recommended; dates YYYY-MM-DD"])
    dv_ccy = DataValidation(type="list", formula1='"USD,CAD,GBP,EUR,SGD"', allow_blank=False)
    ws_e.add_data_validation(dv_ccy)
    dv_ccy.add("B19")
    dv_yn = DataValidation(type="list", formula1='"YES,NO"', allow_blank=False)
    ws_e.add_data_validation(dv_yn)
    dv_yn.add("B10")
    ws_e.column_dimensions["A"].width = 30
    ws_e.column_dimensions["B"].width = 52
    ws_e.column_dimensions["C"].width = 38

    # Sheet 2: Transactions
    ws_t = wb.create_sheet("Transactions")
    ws_t.append(TX_HEADERS)
    for c in range(1, len(TX_HEADERS) + 1):
        ws_t.cell(1, c).fill = hdr_fill
        ws_t.cell(1, c).font = hdr_font

    dv_type = DataValidation(
        type="list",
        formula1='"' + ",".join(t.value for t in TxType) + '"',
        allow_blank=False,
    )
    dv_bkt = DataValidation(
        type="list",
        formula1='"' + ",".join(b.value for b in PlanBucket) + '"',
        allow_blank=False,
    )
    ws_t.add_data_validation(dv_type)
    ws_t.add_data_validation(dv_bkt)
    dv_type.add("D2:D2000")
    dv_bkt.add("E2:E2000")

    if sample_data:
        for t in sample_data.transactions:
            ws_t.append(
                [
                    t.tx_id,
                    t.tx_date.isoformat(),
                    t.trade_date.isoformat() if t.trade_date else "",
                    t.tx_type.value,
                    t.plan_bucket.value,
                    str(t.units),
                    str(t.unit_price),
                    str(t.cash_amount),
                    str(t.book_value),
                    t.ex_div_date.isoformat() if t.ex_div_date else "",
                    t.reference,
                    t.notes,
                ]
            )
    for col, w in zip("ABCDEFGHIJKL", [10, 18, 18, 18, 16, 14, 13, 18, 22, 18, 18, 36]):
        ws_t.column_dimensions[col].width = w

    # Sheet 3: Closing_Summary (for Hard Reconciliation Gates!)
    ws_c = wb.create_sheet("Closing_Summary")
    ws_c.append(["plan_bucket", "closing_units", "closing_bv", "sold_units", "sold_bv"])
    for c in range(1, 6):
        ws_c.cell(1, c).fill = hdr_fill
        ws_c.cell(1, c).font = hdr_font
    if sample_data:
        all_bkts = sorted(
            set(sample_data.controls.closing_units_by_bucket)
            | set(sample_data.controls.sold_units_by_bucket)
        )
        for b in all_bkts:
            ws_c.append(
                [
                    b,
                    str(sample_data.controls.closing_units_by_bucket.get(b, Decimal("0"))),
                    str(sample_data.controls.closing_bv_by_bucket.get(b, Decimal("0"))),
                    str(sample_data.controls.sold_units_by_bucket.get(b, Decimal("0"))),
                    str(sample_data.controls.sold_bv_by_bucket.get(b, Decimal("0"))),
                ]
            )
    for col in "ABCDE":
        ws_c.column_dimensions[col].width = 18

    # Sheet 4: Instructions
    ws_i = wb.create_sheet("Instructions")
    notes = [
        "Generic Foreign Asset Template — ForeignAssetDesk",
        "1. Fill Entity_Info (keep Issuer Country, Custodian Country, and Quote Currency separate).",
        "2. Enter every transaction in chronological order in Transactions (dates as YYYY-MM-DD).",
        "3. For RSU vests: use tx_type = RSU_VEST, cash_amount = 0, book_value = FMV-on-vest total.",
        "4. For Stock Splits: use tx_type = SPLIT, units = split ratio multiplier (e.g. 2 for 2-for-1).",
        "5. For Dividends: enter GROSS dividend in DIVIDEND_GROSS and negative WHT in WHT.",
        "6. For Sales: enter positive units, unit_price, positive gross proceeds in cash_amount & book_value.",
        "7. Fill Closing_Summary so all 5 Hard Reconciliation Gates verify your data before export.",
    ]
    for i, line in enumerate(notes, 1):
        ws_i.cell(i, 1, line).font = Font(name="Calibri", size=10, bold=(i == 1))
    ws_i.column_dimensions["A"].width = 96

    wb.save(out_path)
    return out_path


def parse_generic_excel(xlsx_path: Path) -> CanonicalCaseData:
    """Strictly parses a Generic Excel template into CanonicalCaseData."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    for req in ("Entity_Info", "Transactions", "Closing_Summary"):
        if req not in wb.sheetnames:
            raise ValueError(f"Generic template missing required sheet '{req}'.")

    # Entity_Info
    kv: dict[str, str] = {}
    ws_e = wb["Entity_Info"]
    for r in range(2, ws_e.max_row + 1):
        k = ws_e.cell(r, 1).value
        v = ws_e.cell(r, 2).value
        if k:
            kv[str(k).strip()] = "" if v is None else str(v).strip()

    open_dt = _to_date(kv.get("account_open_date"))
    st_start = _to_date(kv.get("statement_start"))
    st_end = _to_date(kv.get("statement_end"))
    if not (open_dt and st_start and st_end):
        raise ValueError("Entity_Info must specify account_open_date, statement_start, statement_end.")

    entity = EntityProfile(
        issuer_name=kv["issuer_name"],
        issuer_country=kv["issuer_country"],
        issuer_address=kv.get("issuer_address", ""),
        issuer_zip=kv.get("issuer_zip", ""),
        issuer_nature=kv.get("issuer_nature", "Corporation"),
        ticker=kv.get("ticker", ""),
        isin=kv.get("isin", ""),
        exchange=kv.get("exchange", ""),
        is_indian_recognized_exchange=kv.get("is_indian_recognized_exchange", "NO").upper() == "YES",
        custodian_name=kv["custodian_name"],
        custodian_country=kv["custodian_country"],
        custodian_address=kv.get("custodian_address", ""),
        custodian_zip=kv.get("custodian_zip", ""),
        account_type=kv.get("account_type", "Custodial A/c"),
        account_number=kv["account_number"],
        ownership=kv.get("ownership", "Owner"),
        account_open_date=open_dt,
        quote_currency=Currency(kv.get("quote_currency", "USD").upper()),
    )

    # Transactions
    txs: list[CanonicalTransaction] = []
    ws_t = wb["Transactions"]
    for r in range(2, ws_t.max_row + 1):
        tx_date_raw = ws_t.cell(r, 2).value
        tx_type_raw = ws_t.cell(r, 4).value
        if not tx_date_raw and not tx_type_raw:
            continue
        tx_dt = _to_date(tx_date_raw)
        if not tx_dt:
            raise ValueError(f"Transactions row {r}: missing tx_date")
        txs.append(
            CanonicalTransaction(
                tx_id=str(ws_t.cell(r, 1).value or f"G{r-1:04d}"),
                tx_date=tx_dt,
                trade_date=_to_date(ws_t.cell(r, 3).value),
                tx_type=TxType(str(tx_type_raw).strip().upper()),
                plan_bucket=PlanBucket(str(ws_t.cell(r, 5).value or "GENERAL").strip().upper()),
                units=ws_t.cell(r, 6).value,
                unit_price=ws_t.cell(r, 7).value,
                cash_amount=ws_t.cell(r, 8).value,
                book_value=ws_t.cell(r, 9).value,
                ex_div_date=_to_date(ws_t.cell(r, 10).value),
                reference=str(ws_t.cell(r, 11).value or ""),
                notes=str(ws_t.cell(r, 12).value or ""),
            )
        )

    # Closing_Summary
    cu: dict[str, Decimal] = {}
    cbv: dict[str, Decimal] = {}
    su: dict[str, Decimal] = {}
    sbv: dict[str, Decimal] = {}
    ws_c = wb["Closing_Summary"]
    for r in range(2, ws_c.max_row + 1):
        b = ws_c.cell(r, 1).value
        if not b:
            continue
        bk = str(b).strip().upper()
        cu[bk] = Decimal(str(ws_c.cell(r, 2).value or "0"))
        cbv[bk] = Decimal(str(ws_c.cell(r, 3).value or "0"))
        su[bk] = Decimal(str(ws_c.cell(r, 4).value or "0"))
        sbv[bk] = Decimal(str(ws_c.cell(r, 5).value or "0"))

    sold_proc_raw = kv.get("sold_proceeds_total", "")
    controls = StatementControlTotals(
        statement_start=st_start,
        statement_end=st_end,
        closing_units_by_bucket=cu,
        closing_bv_by_bucket=cbv,
        closing_cash=Decimal(kv.get("closing_cash", "0") or "0"),
        sold_units_by_bucket=su,
        sold_bv_by_bucket=sbv,
        sold_proceeds_total=Decimal(sold_proc_raw) if sold_proc_raw else None,
    )

    return CanonicalCaseData(
        adapter_name="generic_excel",
        entity=entity,
        transactions=txs,
        controls=controls,
    )
