"""Adapter 1: Morgan Stanley at Work / Solium Capital ULC PDF parser.

Strictly isolated adapter producing CanonicalCaseData.
Handles:
- International Account Additional Contribution (Employee)
- International Account Basic Contribution (Employee + Employer)
- Opening Value rows where Book Value != Market Value (e.g. 01-Sep-2022!)
- Contributions, Purchases, Dividends (Cash), Income Withholding, DRIP, Sales
- "Withdrawal on <Month DD, YYYY>" settlement blocks (exact Gross/Net Proceeds)
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from pathlib import Path
from typing import Optional

import pdfplumber

from core.schema import (
    CanonicalCaseData,
    CanonicalTransaction,
    Currency,
    EntityProfile,
    PlanBucket,
    StatementControlTotals,
    TxType,
)

DATE_RE = re.compile(r"^(\d{2}-[A-Za-z]{3}-\d{4})$")
AMT_RE = re.compile(r"^\$?\s*-?[\d,]+\.\d+$")


def _parse_date(s: str) -> dt.date:
    return dt.datetime.strptime(s.strip(), "%d-%b-%Y").date()


def _parse_dec(s: str) -> Decimal:
    cleaned = s.replace("$", "").replace(",", "").replace("USD", "").strip()
    if not cleaned:
        return Decimal("0")
    return Decimal(cleaned)


def _extract_section_and_dates(full_text: str) -> tuple[dt.date, dt.date, str, dt.date]:
    m_per = re.search(
        r"Summary Period:\s*(\d{2}-[A-Za-z]{3}-\d{4})\s*to\s*(\d{2}-[A-Za-z]{3}-\d{4})",
        full_text,
    )
    if not m_per:
        raise ValueError("Not a recognized Morgan Stanley at Work Account Summary PDF (missing Summary Period).")
    start_dt, end_dt = _parse_date(m_per.group(1)), _parse_date(m_per.group(2))
    m_acc = re.search(r"Account Number:\s*([A-Za-z0-9\-]+)", full_text)
    acc_no = m_acc.group(1).strip() if m_acc else "UNKNOWN"
    m_entry = re.search(r"Plan Entry\s*:\s*(\d{2}-[A-Za-z]{3}-\d{4})", full_text)
    entry_dt = _parse_date(m_entry.group(1)) if m_entry else start_dt
    return start_dt, end_dt, acc_no, entry_dt


def _bucket_for(section: str, money_type: str) -> PlanBucket:
    mt = money_type.strip().lower()
    if section == "ADDITIONAL":
        return PlanBucket.ADDITIONAL_EE
    if "employer" in mt:
        return PlanBucket.BASIC_ER
    return PlanBucket.BASIC_EE


def _parse_withdrawals(full_text: str) -> list[dict]:
    """Extracts exact settlement date, shares sold, price, gross proceeds, ref."""
    blocks = re.split(r"(?=Withdrawal on\s+[A-Za-z]+\s+\d{1,2},\s+\d{4})", full_text)
    out = []
    for blk in blocks[1:]:
        m_w = re.search(r"Withdrawal on\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})", blk)
        if not m_w:
            continue
        trade_dt = dt.datetime.strptime(m_w.group(1), "%B %d, %Y").date()
        m_ref = re.search(r"Reference Number:\s*([A-Za-z0-9\-]+)", blk)
        m_plan = re.search(r"Savings Plan:\s*(.+)", blk)
        m_src = re.search(r"Source of Money:\s*(Employee|Employer)", blk)
        m_settle = re.search(r"Settlement Date:\s*(\d{2}-[A-Za-z]{3}-\d{4})", blk)
        m_price = re.search(r"Market Price Per Unit:\s*\$([\d,]+\.\d+)", blk)
        m_sh = re.search(r"Shares Sold:\s*([\d,]+\.\d+)", blk)
        m_gross = re.search(r"Gross Proceeds\s*\$([\d,]+\.\d+)", blk)
        if not (m_settle and m_price and m_sh and m_gross):
            continue
        plan_txt = (m_plan.group(1) if m_plan else "").split("Transaction Type")[0].lower()
        src = (m_src.group(1) if m_src else "Employee").lower()
        bucket = (
            PlanBucket.ADDITIONAL_EE
            if "additional" in plan_txt
            else (PlanBucket.BASIC_ER if src == "employer" else PlanBucket.BASIC_EE)
        )
        out.append(
            {
                "ref": m_ref.group(1) if m_ref else "",
                "bucket": bucket,
                "trade_date": trade_dt,
                "settle_date": _parse_date(m_settle.group(1)),
                "price": _parse_dec(m_price.group(1)),
                "shares": _parse_dec(m_sh.group(1)),
                "gross": _parse_dec(m_gross.group(1)),
            }
        )
    return out


def parse_solium_ms_pdf(
    pdf_path: Path,
    entity_overrides: Optional[dict] = None,
) -> CanonicalCaseData:
    """Parses a Morgan Stanley at Work / Solium Capital ULC Account Summary PDF."""
    pdf_path = Path(pdf_path)
    full_texts: list[str] = []
    txs: list[CanonicalTransaction] = []
    warnings: list[str] = []

    section = "ADDITIONAL"
    tx_counter = 0
    sold_bv_by_bucket: dict[str, Decimal] = {}
    sold_units_by_bucket: dict[str, Decimal] = {}
    closing_units_by_bucket: dict[str, Decimal] = {}
    closing_bv_by_bucket: dict[str, Decimal] = {}
    closing_cash = Decimal("0")
    closing_cash_by_section: dict[str, Decimal] = {}
    opening_seen: set[str] = set()

    with pdfplumber.open(pdf_path) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            txt = page.extract_text() or ""
            # Morgan Stanley / Solium PDFs embed zero-width spaces (\u200b) as column separators!
            txt = re.sub(r"[\u200b\u200c\u200d\ufeff\xa0]+", " ", txt)
            txt = "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in txt.splitlines())
            full_texts.append(txt)

            # Parse line-by-line within Activity tables (robust across page breaks!)
            # Note: detect section switch using header wording on page (skip Account Summary dollar rows)
            lines = txt.splitlines()
            for line in lines:
                s = line.strip()
                if (
                    "International Account Basic Contribution" in s
                    and "Savings Plan:" not in s
                    and "$" not in s
                ):
                    section = "BASIC"
                    continue
                if (
                    "International Account Additional Contribution" in s
                    and "Savings Plan:" not in s
                    and "$" not in s
                ):
                    section = "ADDITIONAL"
                    continue

                m_dt = re.match(r"^(\d{2}-[A-Za-z]{3}-\d{4})\s+(.*)$", s)
                if not m_dt:
                    continue
                rest = m_dt.group(2).strip()
                # Ignore header price history lines like "01-Sep-2022 31-Mar-2026 % Change"
                if "% Change" in rest or not any(
                    k in rest
                    for k in (
                        "Opening Value",
                        "Contribution",
                        "You bought",
                        "Dividend (Cash)",
                        "Income Withholding",
                        "Sale",
                        "Closing Value",
                    )
                ):
                    continue
                row_date = _parse_date(m_dt.group(1))
                # Extract numeric tokens (prefixed by optional $)
                num_tokens = re.findall(r"\$-?[\d,]+\.\d+|-?[\d,]+\.\d+", rest)
                money_type = ""
                if "Employee" in rest:
                    money_type = "Employee"
                elif "Employer" in rest:
                    money_type = "Employer"

                if rest.startswith("Opening Value"):
                    if section in opening_seen:
                        continue
                    opening_seen.add(section)
                    # Format: Opening Value  $cash  units  $price  $book_value  $market_value
                    if len(num_tokens) < 4:
                        raise ValueError(f"p.{pno}: unexpected Opening Value line: {s}")
                    o_cash, o_units, o_price, o_bv = [_parse_dec(x) for x in num_tokens[:4]]
                    if o_cash != 0:
                        tx_counter += 1
                        txs.append(
                            CanonicalTransaction(
                                tx_id=f"T{tx_counter:04d}",
                                tx_date=row_date,
                                tx_type=TxType.OPENING_CASH,
                                plan_bucket=PlanBucket.ADDITIONAL_EE if section == "ADDITIONAL" else PlanBucket.BASIC_EE,
                                cash_amount=o_cash,
                                notes=f"{section} Opening Cash",
                                source_page=pno,
                            )
                        )
                    if o_units > 0:
                        if section == "ADDITIONAL":
                            tx_counter += 1
                            txs.append(
                                CanonicalTransaction(
                                    tx_id=f"T{tx_counter:04d}",
                                    tx_date=row_date,
                                    tx_type=TxType.OPENING_SHARES,
                                    plan_bucket=PlanBucket.ADDITIONAL_EE,
                                    units=o_units,
                                    unit_price=o_price,
                                    book_value=o_bv,
                                    notes="Opening Book Value (may differ from Market Value)",
                                    source_page=pno,
                                )
                            )
                        else:
                            # Split Basic opening evenly between Employee & Employer
                            half_u = (o_units / Decimal("2")).quantize(Decimal("0.000001"))
                            half_bv = (o_bv / Decimal("2")).quantize(Decimal("0.01"))
                            for bkt in (PlanBucket.BASIC_EE, PlanBucket.BASIC_ER):
                                tx_counter += 1
                                txs.append(
                                    CanonicalTransaction(
                                        tx_id=f"T{tx_counter:04d}",
                                        tx_date=row_date,
                                        tx_type=TxType.OPENING_SHARES,
                                        plan_bucket=bkt,
                                        units=half_u,
                                        unit_price=o_price,
                                        book_value=half_bv,
                                        notes="Half of Basic Opening Value (Ee + Er split)",
                                        source_page=pno,
                                    )
                                )
                elif rest.startswith("Closing Value"):
                    if len(num_tokens) < 4:
                        raise ValueError(f"p.{pno}: unexpected Closing Value line: {s}")
                    c_cash, c_units, _c_price, c_bv = [_parse_dec(x) for x in num_tokens[:4]]
                    closing_cash_by_section[section] = c_cash
                    if section == "ADDITIONAL":
                        closing_units_by_bucket[PlanBucket.ADDITIONAL_EE.value] = c_units
                        closing_bv_by_bucket[PlanBucket.ADDITIONAL_EE.value] = c_bv
                    else:
                        half_u = (c_units / Decimal("2")).quantize(Decimal("0.000001"))
                        half_bv = (c_bv / Decimal("2")).quantize(Decimal("0.01"))
                        closing_units_by_bucket[PlanBucket.BASIC_EE.value] = half_u
                        closing_units_by_bucket[PlanBucket.BASIC_ER.value] = half_u
                        closing_bv_by_bucket[PlanBucket.BASIC_EE.value] = half_bv
                        closing_bv_by_bucket[PlanBucket.BASIC_ER.value] = half_bv
                elif rest.startswith("Contribution"):
                    tx_counter += 1
                    txs.append(
                        CanonicalTransaction(
                            tx_id=f"T{tx_counter:04d}",
                            tx_date=row_date,
                            tx_type=TxType.CONTRIBUTION,
                            plan_bucket=_bucket_for(section, money_type),
                            cash_amount=_parse_dec(num_tokens[0]),
                            source_page=pno,
                        )
                    )
                elif rest.startswith("You bought"):
                    if len(num_tokens) < 4:
                        raise ValueError(f"p.{pno}: unexpected You bought line: {s}")
                    cash, units, price, bv = [_parse_dec(x) for x in num_tokens[:4]]
                    tx_counter += 1
                    txs.append(
                        CanonicalTransaction(
                            tx_id=f"T{tx_counter:04d}",
                            tx_date=row_date,
                            tx_type=TxType.BUY,
                            plan_bucket=_bucket_for(section, money_type),
                            units=units,
                            unit_price=price,
                            cash_amount=cash,
                            book_value=bv,
                            source_page=pno,
                        )
                    )
                elif rest.startswith("Dividend (Cash)"):
                    tx_counter += 1
                    txs.append(
                        CanonicalTransaction(
                            tx_id=f"T{tx_counter:04d}",
                            tx_date=row_date,
                            tx_type=TxType.DIVIDEND_GROSS,
                            plan_bucket=_bucket_for(section, money_type),
                            cash_amount=_parse_dec(num_tokens[0]),
                            source_page=pno,
                        )
                    )
                elif rest.startswith("Income Withholding"):
                    tx_counter += 1
                    txs.append(
                        CanonicalTransaction(
                            tx_id=f"T{tx_counter:04d}",
                            tx_date=row_date,
                            tx_type=TxType.WHT,
                            plan_bucket=_bucket_for(section, money_type),
                            cash_amount=_parse_dec(num_tokens[0]),
                            source_page=pno,
                        )
                    )
                elif rest.startswith("Sale"):
                    # Activity table Sale row gives exact sold units & Book Value relieved!
                    if len(num_tokens) < 3:
                        raise ValueError(f"p.{pno}: unexpected Sale line: {s}")
                    s_units, _s_price, s_bv = [abs(_parse_dec(x)) for x in num_tokens[:3]]
                    bkt = _bucket_for(section, money_type)
                    sold_units_by_bucket[bkt.value] = (
                        sold_units_by_bucket.get(bkt.value, Decimal("0")) + s_units
                    )
                    sold_bv_by_bucket[bkt.value] = (
                        sold_bv_by_bucket.get(bkt.value, Decimal("0")) + s_bv
                    )

    full_text = "\n".join(full_texts)
    start_dt, end_dt, acc_no, entry_dt = _extract_section_and_dates(full_text)

    # Pair Activity Sale lines with Withdrawal settlement blocks (exact gross proceeds!)
    withdrawals = _parse_withdrawals(full_text)
    sold_proceeds_total = Decimal("0")
    for w in withdrawals:
        tx_counter += 1
        txs.append(
            CanonicalTransaction(
                tx_id=f"T{tx_counter:04d}",
                tx_date=w["settle_date"],
                trade_date=w["trade_date"],
                tx_type=TxType.SALE,
                plan_bucket=w["bucket"],
                units=w["shares"],
                unit_price=w["price"],
                cash_amount=w["gross"],
                book_value=w["gross"],
                reference=w["ref"],
                notes="Ad Hoc Real Time Withdrawal — Wire to bank account",
            )
        )
        tx_counter += 1
        txs.append(
            CanonicalTransaction(
                tx_id=f"T{tx_counter:04d}",
                tx_date=w["settle_date"],
                trade_date=w["trade_date"],
                tx_type=TxType.WIRE_OUT,
                plan_bucket=w["bucket"],
                cash_amount=-w["gross"],
                reference=w["ref"],
                notes="Sale proceeds wired out to Indian bank",
            )
        )
        sold_proceeds_total += w["gross"]

    # Detect DRIP buys (buys occurring within 10 days after a dividend payout of equal net amount)
    div_dates_by_bucket: dict[tuple[PlanBucket, Decimal], dt.date] = {}
    wht_map: dict[tuple[PlanBucket, dt.date], Decimal] = {}
    for t in txs:
        if t.tx_type == TxType.WHT:
            wht_map[(t.plan_bucket, t.tx_date)] = wht_map.get(
                (t.plan_bucket, t.tx_date), Decimal("0")
            ) + abs(t.cash_amount)
    for t in txs:
        if t.tx_type == TxType.DIVIDEND_GROSS:
            net = t.cash_amount - wht_map.get((t.plan_bucket, t.tx_date), Decimal("0"))
            div_dates_by_bucket[(t.plan_bucket, net)] = t.tx_date
    for t in txs:
        if t.tx_type == TxType.BUY:
            key = (t.plan_bucket, t.book_value)
            d_dt = div_dates_by_bucket.get(key)
            if d_dt and 0 <= (t.tx_date - d_dt).days <= 12:
                t.tx_type = TxType.DRIP
                t.notes = f"DRIP from {d_dt.isoformat()} dividend"

    closing_cash = sum(closing_cash_by_section.values(), Decimal("0"))
    txs.sort(key=lambda x: (x.tx_date, x.tx_id))

    defaults = dict(
        issuer_name="CGI Inc.",
        issuer_country="Canada",
        issuer_address="1350 Rene-Levesque Blvd West, 25th Floor, Montreal, Quebec",
        issuer_zip="H3G 1T4",
        issuer_nature="Corporation",
        ticker="GIB",
        exchange="NYSE",
        is_indian_recognized_exchange=False,
        custodian_name="Solium Capital ULC (Shareworks by Morgan Stanley)",
        custodian_country="Canada",
        custodian_address="Suite 1500, 600 - 3rd Avenue S.W., Calgary, Alberta",
        custodian_zip="T2P0G5",
        account_type="Custodial A/c",
        account_number=acc_no,
        ownership="Owner",
        account_open_date=entry_dt,
        quote_currency=Currency.USD,
    )
    if entity_overrides:
        defaults.update(entity_overrides)

    return CanonicalCaseData(
        adapter_name="solium_ms_pdf",
        entity=EntityProfile(**defaults),
        transactions=txs,
        controls=StatementControlTotals(
            statement_start=start_dt,
            statement_end=end_dt,
            closing_units_by_bucket=closing_units_by_bucket,
            closing_bv_by_bucket=closing_bv_by_bucket,
            closing_cash=closing_cash,
            sold_units_by_bucket=sold_units_by_bucket,
            sold_bv_by_bucket=sold_bv_by_bucket,
            sold_proceeds_total=sold_proceeds_total if withdrawals else None,
        ),
        warnings=warnings,
    )
