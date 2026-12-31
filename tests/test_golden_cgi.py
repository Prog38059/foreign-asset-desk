"""Offline Golden Test Suite for ForeignAssetDesk Phase 1.

Uses ONLY anonymized fixtures (ZERO client PII) so pytest runs anywhere
offline and guards every calculation rule to ₹0.00 / 0.000000 sh.
"""
from __future__ import annotations

import datetime as dt
import shutil
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest

from core.adapters.generic_excel import generate_generic_template, parse_generic_excel
from core.fastds_engine import compute_fastds_2026
from core.fx_market import MarketOHLCStore, SBIRateStore, sbi_ref_page_label
from core.itr3_engine import compute_itr3
from core.ledger import build_fifo_ledger, r0
from core.reconcile import run_reconciliation_gates
from core.rules_registry import is_long_term_foreign_share
from core.schema import (
    BrandingSettings,
    CanonicalCaseData,
    CanonicalTransaction,
    Currency,
    EntityProfile,
    PlanBucket,
    PracticeType,
    StatementControlTotals,
    TxType,
)
from core.storage import CaseLockedError, CaseStore, VersionConflictError

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def golden_data() -> CanonicalCaseData:
    return CanonicalCaseData.model_validate_json(
        (FIXTURES / "cgi_anonymized_case.json").read_text(encoding="utf-8")
    )


@pytest.fixture()
def offline_stores(tmp_path: Path) -> tuple[SBIRateStore, MarketOHLCStore]:
    cache = tmp_path / "shared_cache"
    (cache / "market_ohlc").mkdir(parents=True)
    shutil.copy2(FIXTURES / "sbi_usd_fixture.csv", cache / "SBI_REFERENCE_RATES_USD.csv")
    shutil.copy2(FIXTURES / "gib_ohlc_fixture.json", cache / "market_ohlc" / "GIB.json")
    return SBIRateStore(cache), MarketOHLCStore(cache)


def test_five_reconciliation_gates_pass(golden_data: CanonicalCaseData):
    rep = run_reconciliation_gates(golden_data)
    assert rep.all_passed, [g for g in rep.blocking_failures]
    codes = {g.code for g in rep.gates}
    assert codes == {
        "G1_UNITS",
        "G2_BOOK_VALUE",
        "G3_CASH_LEDGER",
        "G4_DIVIDEND_WHT",
        "G5_SALE_PROCEEDS",
    }


def test_negative_reconciliation_empty_fails(golden_data: CanonicalCaseData):
    empty = golden_data.model_copy(update={"transactions": []})
    rep = run_reconciliation_gates(empty)
    assert not rep.all_passed
    assert rep.gates[0].code == "G0_NON_EMPTY"


def test_negative_reconciliation_catches_common_errors(golden_data: CanonicalCaseData):
    # 1. Missing 09-May-2025 Basic Ee/Er lot (exact real-world Gemini/Book1 mistake!)
    dropped = golden_data.model_copy(
        update={
            "transactions": [
                t
                for t in golden_data.transactions
                if not (
                    t.tx_date == dt.date(2025, 5, 9)
                    and t.tx_type == TxType.BUY
                    and t.plan_bucket == PlanBucket.BASIC_EE
                )
            ]
        }
    )
    rep_drop = run_reconciliation_gates(dropped)
    assert not rep_drop.all_passed
    failed = {g.code for g in rep_drop.blocking_failures}
    assert {"G1_UNITS", "G3_CASH_LEDGER"}.issubset(failed)
    assert "Insufficient BASIC_EE units" in next(
        g.diff for g in rep_drop.blocking_failures if g.code == "G1_UNITS"
    )

    # 2. Doubled 01-Sep-2022 Basic opening shares (exact real-world Book1 mistake!)
    basic_open = next(
        t
        for t in golden_data.transactions
        if t.tx_type == TxType.OPENING_SHARES and t.plan_bucket == PlanBucket.BASIC_EE
    )
    dup_open = golden_data.model_copy(
        update={
            "transactions": golden_data.transactions
            + [basic_open.model_copy(update={"tx_id": "DUP_OPEN"})]
        }
    )
    rep_dup = run_reconciliation_gates(dup_open)
    assert not rep_dup.all_passed
    assert {"G1_UNITS", "G2_BOOK_VALUE"}.issubset(
        {g.code for g in rep_dup.blocking_failures}
    )

    # 3. Opening Market Value ($228.07) used instead of Book Value ($243.40)!
    mv_txs = []
    for t in golden_data.transactions:
        if t.tx_type == TxType.OPENING_SHARES and t.plan_bucket == PlanBucket.ADDITIONAL_EE:
            mv_txs.append(t.model_copy(update={"book_value": Decimal("228.07")}))
        else:
            mv_txs.append(t)
    rep_mv = run_reconciliation_gates(golden_data.model_copy(update={"transactions": mv_txs}))
    assert not rep_mv.all_passed
    assert "G2_BOOK_VALUE" in {g.code for g in rep_mv.blocking_failures}

    # 4. WHT without gross dividend
    no_div = golden_data.model_copy(
        update={
            "transactions": [
                t for t in golden_data.transactions if t.tx_type != TxType.DIVIDEND_GROSS
            ]
        }
    )
    rep_div = run_reconciliation_gates(no_div)
    assert "G4_DIVIDEND_WHT" in {g.code for g in rep_div.blocking_failures}

    # 5. Mismatched sale proceeds control
    bad_ctrl = golden_data.controls.model_copy(
        update={"sold_proceeds_total": Decimal("9568.00")}
    )
    rep_sale = run_reconciliation_gates(golden_data.model_copy(update={"controls": bad_ctrl}))
    assert "G5_SALE_PROCEEDS" in {g.code for g in rep_sale.blocking_failures}


def test_itr3_golden_numbers_exact_decimal(
    golden_data: CanonicalCaseData,
    offline_stores: tuple[SBIRateStore, MarketOHLCStore],
):
    sbi, ohlc = offline_stores
    res = compute_itr3(
        golden_data,
        "2026-27",
        sbi,
        ohlc,
        average_tax_rate_pct=Decimal("10.40"),
    )

    # Units & Cost Basis (USD)
    assert res.sold_units == Decimal("87.625708")
    assert res.held_units == Decimal("21.785202")
    assert res.sold_bv_ccy == Decimal("8929.14")
    assert res.held_bv_ccy == Decimal("2109.29")

    # Schedule FA Table A3 (116 lots, 46 utility rows; exact Decimal ROUND_HALF_UP)
    assert len(res.a3_lots) == 116
    assert len(res.a3_grouped) == 46
    assert res.a3_init_inr == Decimal("928195.15")
    assert res.a3_peak_inr == Decimal("1103457.04")
    assert sum((g.peak_inr_winman for g in res.a3_grouped), Decimal("0")) == Decimal("1103467.03")
    assert sum((r0(g.peak_inr_winman) for g in res.a3_grouped), Decimal("0")) == Decimal("1103469")
    assert res.a3_close_inr == Decimal("179903.98")
    assert res.a3_div_inr == Decimal("1764.86")
    assert res.a3_div_inr == res.a2.cy_gross_div_inr  # Exact tie (zero rounding drift!)
    assert res.a3_sale_inr == Decimal("820367.69")

    # Schedule FA Table A2 (Custodial Account Cash)
    assert res.a2.opening_cash_ccy == Decimal("317.28")
    assert res.a2.opening_cash_inr == Decimal("27032.26")
    assert res.a2.closing_cash_ccy == Decimal("438.89")
    assert res.a2.closing_cash_inr == Decimal("39267.49")
    assert res.a2.peak_cash_incl_wire_date == dt.date(2025, 6, 13)
    assert res.a2.peak_cash_incl_wire_ccy == Decimal("10028.56")
    assert res.a2.peak_cash_incl_wire_inr == Decimal("859949.02")
    assert res.a2.peak_cash_excl_wire_date == dt.date(2025, 4, 29)
    assert res.a2.peak_cash_excl_wire_ccy == Decimal("469.60")
    assert res.a2.peak_cash_excl_wire_inr == Decimal("39775.12")
    assert res.a2.cy_gross_div_ccy == Decimal("20.43")
    assert res.a2.cy_gross_div_inr == Decimal("1764.86")

    # Schedule CG (Rule 115, exact calendar-day > 24m)
    assert res.ltcg_lots_count == 21
    assert res.stcg_lots_count == 69
    assert res.ltcg_fvc_inr == Decimal("208711.33")
    assert res.ltcg_cost_inr == Decimal("159281.26")
    assert res.ltcg_gain_inr == Decimal("49430.07")
    assert res.stcg_fvc_inr == Decimal("605437.79")
    assert res.stcg_cost_inr == Decimal("582708.39")
    assert res.stcg_gain_inr == Decimal("22729.40")
    assert res.ltcg_gain_inr + res.stcg_gain_inr == Decimal("72159.47")

    # Cross-schedule FX explanation (A3 exact 85.75 vs CG Rule 115 85.10 = ₹0.65/USD)
    diff_fx = res.a3_sale_inr - (res.ltcg_fvc_inr + res.stcg_fvc_inr)
    assert Decimal("6218.50") <= diff_fx <= Decimal("6218.60")

    # FY 2025-26 Schedule OS & Rule 128(5) FTC
    assert res.fy_os_gross_ccy == Decimal("16.76")
    assert res.fy_os_gross_inr == Decimal("1459.25")
    assert res.fy_os_wht_ccy == Decimal("4.21")
    assert res.fy_os_wht_inr == Decimal("366.57")
    assert res.ftc_tax_payable_india_inr == Decimal("152")
    assert res.ftc_relief_inr == Decimal("152")

    # Exact holding-period boundary lots inside computed CG table
    lot_jun15 = [x for x in res.cg_lots if x.acq_date == dt.date(2023, 6, 15)]
    lot_may15 = [x for x in res.cg_lots if x.acq_date == dt.date(2023, 5, 15)]
    assert lot_jun15 and all(x.holding_days == 729 and x.classification == "STCG" for x in lot_jun15)
    assert lot_may15 and all(x.holding_days == 760 and x.classification == "LTCG" for x in lot_may15)


def test_holding_period_and_sbi_page_swap(offline_stores: tuple[SBIRateStore, MarketOHLCStore]):
    assert not is_long_term_foreign_share(dt.date(2023, 6, 15), dt.date(2025, 6, 13))
    assert not is_long_term_foreign_share(dt.date(2023, 6, 15), dt.date(2025, 6, 15))
    assert is_long_term_foreign_share(dt.date(2023, 6, 15), dt.date(2025, 6, 16))
    assert is_long_term_foreign_share(dt.date(2023, 5, 15), dt.date(2025, 6, 13))

    assert sbi_ref_page_label(dt.date(2023, 11, 30)) == "Page 2 (₹10L–20L Ref)"
    assert sbi_ref_page_label(dt.date(2023, 12, 1)) == "Page 1 (₹10L–20L Ref)"

    sbi, _ = offline_stores
    sbi.overrides["USD:2025-06-13"] = Decimal("85.80")
    ov = sbi.get_tt_buy(dt.date(2025, 6, 13), "USD")
    assert ov.tt_buy == Decimal("85.80")
    assert ov.pdf_page_label == "Manual Override"


def test_fastds_2026_valuation_and_bma_20l(
    golden_data: CanonicalCaseData,
    offline_stores: tuple[SBIRateStore, MarketOHLCStore],
):
    _, ohlc = offline_stores
    fd0 = compute_fastds_2026(golden_data, ohlc)
    assert fd0.valuation_date == dt.date(2026, 3, 31)
    assert fd0.deadline == dt.date(2027, 1, 31)
    assert fd0.fx_rate_used == Decimal("94.6543")
    assert fd0.units_on_val_date == Decimal("38.880985")
    assert fd0.market_price_ccy == Decimal("73.1")
    assert fd0.market_value_ccy == Decimal("2842.20")
    assert fd0.cash_on_val_date_ccy == Decimal("0.00")
    assert fd0.total_inr == Decimal("269026.45")
    assert fd0.bma_20l_relief_applies is True
    assert "Category A" in fd0.category_hint

    fd_over = compute_fastds_2026(
        golden_data, ohlc, other_foreign_movable_assets_inr=Decimal("1800000")
    )
    assert fd_over.aggregate_movable_assets_inr == Decimal("2069026.45")
    assert fd_over.bma_20l_relief_applies is False


def test_generic_excel_roundtrip_matches_golden(
    golden_data: CanonicalCaseData,
    offline_stores: tuple[SBIRateStore, MarketOHLCStore],
    tmp_path: Path,
):
    xlsx = tmp_path / "roundtrip.xlsx"
    generate_generic_template(xlsx, sample_data=golden_data)
    parsed = parse_generic_excel(xlsx)
    assert run_reconciliation_gates(parsed).all_passed

    sbi, ohlc = offline_stores
    r1 = compute_itr3(golden_data, "2026-27", sbi, ohlc)
    r2_res = compute_itr3(parsed, "2026-27", sbi, ohlc)
    assert r2_res.a3_init_inr == r1.a3_init_inr
    assert r2_res.a3_peak_inr == r1.a3_peak_inr
    assert r2_res.a3_close_inr == r1.a3_close_inr
    assert r2_res.a3_div_inr == r1.a3_div_inr
    assert r2_res.a3_sale_inr == r1.a3_sale_inr
    assert r2_res.ltcg_gain_inr == r1.ltcg_gain_inr
    assert r2_res.stcg_gain_inr == r1.stcg_gain_inr
    assert r2_res.fy_os_gross_inr == r1.fy_os_gross_inr


def test_rsu_and_stock_split_ledger():
    data = CanonicalCaseData(
        adapter_name="synthetic_rsu_split",
        entity=EntityProfile(
            issuer_name="Example Corp",
            issuer_country="United States",
            custodian_name="Example Broker",
            custodian_country="United States",
            account_number="EX-001",
            account_open_date=dt.date(2024, 1, 1),
            quote_currency=Currency.USD,
        ),
        transactions=[
            CanonicalTransaction(
                tx_id="R1",
                tx_date=dt.date(2024, 1, 10),
                tx_type=TxType.RSU_VEST,
                plan_bucket=PlanBucket.RSU,
                units=Decimal("10"),
                unit_price=Decimal("200"),
                book_value=Decimal("2000"),
            ),
            CanonicalTransaction(
                tx_id="S1",
                tx_date=dt.date(2024, 6, 1),
                tx_type=TxType.SPLIT,
                plan_bucket=PlanBucket.RSU,
                units=Decimal("2"),
            ),
            CanonicalTransaction(
                tx_id="SL1",
                tx_date=dt.date(2025, 2, 1),
                tx_type=TxType.SALE,
                plan_bucket=PlanBucket.RSU,
                units=Decimal("5"),
                unit_price=Decimal("120"),
                cash_amount=Decimal("600"),
                book_value=Decimal("600"),
            ),
        ],
        controls=StatementControlTotals(
            statement_start=dt.date(2024, 1, 1),
            statement_end=dt.date(2025, 12, 31),
            closing_units_by_bucket={"RSU": Decimal("15")},
            closing_bv_by_bucket={"RSU": Decimal("1500")},
            closing_cash=Decimal("600"),
            sold_units_by_bucket={"RSU": Decimal("5")},
            sold_bv_by_bucket={"RSU": Decimal("500")},
            sold_proceeds_total=Decimal("600"),
        ),
    )
    assert run_reconciliation_gates(data).all_passed
    led = build_fifo_ledger(data)
    assert led.open_lots[0].rem_units == Decimal("15")
    assert led.open_lots[0].rem_bv == Decimal("1500.00")
    assert led.sold_matches[0].cost_bv == Decimal("500.00")
    assert len(led.split_warnings) == 1


def test_case_store_lifecycle_lock_rollforward_and_bundle(
    golden_data: CanonicalCaseData, tmp_path: Path
):
    store = CaseStore(tmp_path / "office_data")
    # Branding settings toggles
    bs = BrandingSettings(
        show_ca_branding=True,
        practice_type=PracticeType.FIRM_LLP,
        auto_wp_ref=True,
        wp_prefix="FAD",
        firm_name="Demo Associates LLP",
        frn="000000S",
    )
    store.save_settings(bs)
    assert store.load_settings().practice_type == PracticeType.FIRM_LLP

    # Create isolated AY 2026-27 file
    cf = store.create_case("DEMO_01", "Sample Taxpayer", "2026-27", golden_data, prepared_by="Staff A")
    assert cf.wp_ref == "FAD/2026-27/001"
    assert cf.version == 1

    # Save increments version; stale version raises VersionConflictError
    cf2 = store.save_case(cf, expected_version=1, actor="Staff A")
    assert cf2.version == 2
    with pytest.raises(VersionConflictError):
        store.save_case(cf2, expected_version=1, actor="Staff B")

    # Lock blocks edits; unlock requires non-empty reason
    locked = store.lock_case("DEMO_01", "2026-27", actor="Partner")
    assert locked.status.value == "LOCKED"
    with pytest.raises(CaseLockedError):
        store.save_case(locked, expected_version=locked.version, actor="Staff A")
    with pytest.raises(ValueError):
        store.unlock_case("DEMO_01", "2026-27", actor="Partner", reason="   ")
    unlocked = store.unlock_case("DEMO_01", "2026-27", actor="Partner", reason="Add revised Form 16")
    assert unlocked.status.value == "DRAFT"

    # Roll forward 2026-27 -> 2027-28: ONLY 26 open lots (21.785202 sh), 0 sold lots, Jan-Mar 2026 kept!
    rolled = store.roll_forward("DEMO_01", "2026-27", "2027-28", actor="Staff A")
    assert rolled.rolled_from_ay == "2026-27"
    assert rolled.wp_ref == "FAD/2027-28/001"
    open_carried = [t for t in rolled.data.transactions if t.tx_type == TxType.OPENING_SHARES]
    assert len(open_carried) == 26
    assert sum((t.units for t in open_carried), Decimal("0")) == Decimal("21.785202")
    assert all(t.tx_type != TxType.SALE for t in rolled.data.transactions)
    assert rolled.data.controls.closing_cash == Decimal("438.89")
    jan_mar_2026 = [t for t in rolled.data.transactions if t.tx_date >= dt.date(2026, 1, 1) and t.tx_type in (TxType.BUY, TxType.DRIP)]
    assert len(jan_mar_2026) == 12  # 4 dates x 3 plan buckets (Jan, Feb, Mar, DRIP)

    # Portable .zip bundle export & verified import
    bundle = tmp_path / "demo_bundle.zip"
    store.export_bundle("DEMO_01", "2026-27", bundle)
    store2 = CaseStore(tmp_path / "office_data_restored")
    restored = store2.import_bundle(bundle)
    assert restored.client_id == "DEMO_01"
    assert restored.version == unlocked.version

    # Tampered zip fails SHA-256 verification
    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(bundle, "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
        for item in zin.infolist():
            raw = zin.read(item.filename)
            if item.filename == "case.json":
                raw = raw.replace(b"Sample Taxpayer", b"Tamper Taxpayer")
            zout.writestr(item, raw)
    with pytest.raises(ValueError, match="Checksum mismatch"):
        store2.import_bundle(tampered, overwrite=True)

    # Zip-slip path traversal rejected
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(bundle, "r") as zin, zipfile.ZipFile(evil, "w") as zout:
        import hashlib, json
        for item in zin.infolist():
            if item.filename == "MANIFEST_SHA256.json":
                m = json.loads(zin.read(item.filename).decode("utf-8"))
                payload = b"pwn"
                m["../escaped.txt"] = hashlib.sha256(payload).hexdigest()
                zout.writestr(item.filename, json.dumps(m))
                zout.writestr("../escaped.txt", payload)
            else:
                zout.writestr(item, zin.read(item.filename))
    with pytest.raises(ValueError, match="Unsafe path"):
        store2.import_bundle(evil, overwrite=True)
