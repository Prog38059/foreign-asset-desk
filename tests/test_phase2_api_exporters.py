"""Phase 2 End-to-End Tests: FastAPI API + Exporters (Excel, Winman TSV, Audit PDF)."""
from __future__ import annotations

import io
import os
import shutil
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from core.adapters.generic_excel import generate_generic_template
from core.schema import CanonicalCaseData

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture()
def api_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_root = tmp_path / "fad_data"
    cache = data_root / "shared_cache"
    (cache / "market_ohlc").mkdir(parents=True)
    shutil.copy2(FIXTURES / "sbi_usd_fixture.csv", cache / "SBI_REFERENCE_RATES_USD.csv")
    shutil.copy2(FIXTURES / "gib_ohlc_fixture.json", cache / "market_ohlc" / "GIB.json")

    monkeypatch.setenv("FOREIGN_ASSET_DATA_ROOT", str(data_root))
    import importlib
    import app.main as app_main

    importlib.reload(app_main)
    client = TestClient(app_main.app)
    return client, data_root


def test_health_index_and_template(api_env):
    client, _ = api_env
    r_idx = client.get("/")
    assert r_idx.status_code == 200
    assert "ForeignAssetDesk" in r_idx.text
    assert r_idx.headers.get("x-content-type-options") == "nosniff"

    r_hp = client.get("/api/health")
    assert r_hp.status_code == 200
    hp = r_hp.json()
    assert hp["ok"] is True
    assert "2026-27" in hp["assessment_years"]

    r_tpl = client.get("/api/cases/template.xlsx")
    assert r_tpl.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_tpl.content))
    assert {"Entity_Info", "Transactions", "Closing_Summary", "Instructions"}.issubset(wb.sheetnames)

    # Phase 3: verify all 7 Visual Guide screenshots are served properly
    for img in (
        "01_dashboard.png",
        "02_recon_gates.png",
        "03_table_a3.png",
        "04_table_a2.png",
        "05_cg_os_ftc.png",
        "06_fastds_2026.png",
        "07_settings_branding.png",
    ):
        r_img = client.get(f"/static/guide/{img}")
        assert r_img.status_code == 200, img
        assert r_img.headers.get("content-type", "").startswith("image/png")
        assert r_img.content.startswith(b"\x89PNG")
        assert f"/static/guide/{img}" in r_idx.text


def test_full_api_workflow_branding_lock_rollforward_and_exports(api_env, tmp_path: Path):
    client, data_root = api_env
    golden = CanonicalCaseData.model_validate_json(
        (FIXTURES / "cgi_anonymized_case.json").read_text(encoding="utf-8")
    )
    xlsx_in = tmp_path / "demo_upload.xlsx"
    generate_generic_template(xlsx_in, sample_data=golden)

    # Upload & create isolated client-year case
    with xlsx_in.open("rb") as f:
        r_up = client.post(
            "/api/cases/upload",
            files={"file": ("demo_upload.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={
                "client_id": "DEMO_API",
                "client_label": "Demo Taxpayer",
                "assessment_year": "2026-27",
                "adapter": "generic_excel",
                "prepared_by": "Staff One",
            },
        )
    assert r_up.status_code == 200, r_up.text
    payload = r_up.json()
    assert payload["reconciliation"]["all_passed"] is True
    assert payload["computation"]["a3_init_inr"] == "928195.15"
    assert payload["computation"]["a3_peak_winman_rounded"] == "1103469"
    assert payload["computation"]["a2"]["peak_cash_excl_wire_ccy"] == "469.60"
    assert payload["fastds"]["total_inr"] == "269026.45"

    # Frozen rates snapshot created on disk
    fdir = data_root / "clients" / "DEMO_API" / "AY_2026-27" / "frozen_rates"
    assert (fdir / "sbi_snapshot.json").exists()
    assert (fdir / "GIB_bars.json").exists()

    # Exact Winman TSV copy packs (46 rows A3, 2 rows A2)
    a3_lines = payload["winman"]["a3_tsv"].splitlines()
    a2_lines = payload["winman"]["a2_tsv"].splitlines()
    assert len(a3_lines) == 46
    assert len(a3_lines[0].split("\t")) == 11
    assert len(a2_lines) == 2
    assert len(a2_lines[0].split("\t")) == 12
    assert a2_lines[0].split("\t")[10] == "1765"
    assert a2_lines[1].split("\t")[10] == "820368"

    # Save FTC % and other movable assets; stale version rejected with 409
    v = payload["case"]["version"]
    r_save = client.put(
        "/api/cases/DEMO_API/2026-27",
        json={
            "expected_version": v,
            "actor": "Staff One",
            "average_tax_rate_pct": "10.40",
            "other_foreign_movable_assets_inr": "1800000",
            "reviewer_notes": "Form 16 Part B perquisite confirmed by client.",
        },
    )
    assert r_save.status_code == 200
    saved = r_save.json()
    assert saved["computation"]["ftc_relief_inr"] == "152"
    assert saved["fastds"]["bma_20l_relief_applies"] is False

    r_stale = client.put(
        "/api/cases/DEMO_API/2026-27",
        json={"expected_version": v, "actor": "Staff Two"},
    )
    assert r_stale.status_code == 409

    # Lock & unlock rules
    r_lock = client.post("/api/cases/DEMO_API/2026-27/lock", json={"actor": "Partner A"})
    assert r_lock.status_code == 200
    lv = r_lock.json()["case"]["version"]
    assert r_lock.json()["case"]["status"] == "LOCKED"

    r_edit_locked = client.put(
        "/api/cases/DEMO_API/2026-27",
        json={"expected_version": lv, "actor": "Staff Two"},
    )
    assert r_edit_locked.status_code == 423

    r_ul_bad = client.post("/api/cases/DEMO_API/2026-27/unlock", json={"actor": "Partner A", "reason": "  "})
    assert r_ul_bad.status_code == 400
    r_ul = client.post("/api/cases/DEMO_API/2026-27/unlock", json={"actor": "Partner A", "reason": "Update note"})
    assert r_ul.status_code == 200
    assert r_ul.json()["case"]["status"] == "DRAFT"

    # Branding toggles reflected in Audit HTML (OFF -> Proprietorship -> Firm/LLP + include_legal_sop)
    r_off = client.get("/api/cases/DEMO_API/2026-27/export/html")
    assert r_off.status_code == 200
    assert "Demo Firm LLP" not in r_off.text
    assert "SECTION 1" in r_off.text  # default include_legal_sop=True
    assert "SECTION 2" in r_off.text
    assert "APPENDIX A" in r_off.text
    assert "31-Dec-2022" in r_off.text  # auto-computed prior-year snapshot!
    assert "India–Canada DTAA" in r_off.text  # static verified DTAA lookup
    assert "Form 16 Part B perquisite confirmed by client." in r_off.text  # Reviewer Notes!

    client.put(
        "/api/settings",
        json={
            "show_ca_branding": True,
            "practice_type": "PROPRIETORSHIP",
            "auto_wp_ref": True,
            "wp_prefix": "FAD",
            "proprietor_name": "CA Demo Proprietor",
            "membership_no": "299999",
            "show_udin_line": True,
            "include_legal_sop": False,
            "staff_names": ["Staff One"],
        },
    )
    r_prop = client.get("/api/cases/DEMO_API/2026-27/export/html")
    assert "CA Demo Proprietor" in r_prop.text
    assert "299999" in r_prop.text
    assert "UDIN:" in r_prop.text
    assert "SECTION 1" not in r_prop.text  # lean summary when toggled OFF

    client.put(
        "/api/settings",
        json={
            "show_ca_branding": True,
            "practice_type": "FIRM_LLP",
            "auto_wp_ref": True,
            "firm_name": "Demo Firm LLP",
            "frn": "001234S",
            "partner_names": ["CA Alpha", "CA Beta"],
            "show_udin_line": False,
            "include_legal_sop": True,
        },
    )
    r_firm = client.get("/api/cases/DEMO_API/2026-27/export/html")
    assert "Demo Firm LLP" in r_firm.text
    assert "001234S" in r_firm.text
    assert "UDIN:" not in r_firm.text
    assert "SECTION 1" in r_firm.text

    # 9-Tab Excel export (verify live cross-sheet formulas, hyperlinks, prior years)
    r_xl = client.get("/api/cases/DEMO_API/2026-27/export/excel")
    assert r_xl.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(r_xl.content), data_only=False)
    assert len(wb.sheetnames) == 9
    assert "1_Audit_Report_&_Guide" in wb.sheetnames
    assert "2_FA_A3_ByDate_UTILITY" in wb.sheetnames
    assert "9_Prior_Years_&_FASTDS_Check" in wb.sheetnames
    ws_a3 = wb["2_FA_A3_ByDate_UTILITY"]
    assert str(ws_a3.cell(ws_a3.max_row, 7).value).startswith("=SUM(")
    assert str(ws_a3.cell(5, 7).value).startswith("=ROUND(")
    assert str(ws_a3.cell(5, 14).value).startswith("=SUMIFS(")
    ws_sbi = wb["7_SBI_TTBR_&_Price_Audit"]
    assert str(ws_sbi.cell(5, 7).value).startswith("=HYPERLINK(")
    ws_cg = wb["5_CG_Rule115"]
    assert str(ws_cg.cell(5, 2).value).startswith("=COUNTIF(")
    ws_os = wb["6_Dividends_OS_FSI_TR_Form67"]
    assert any(str(ws_os.cell(r, 7).value).startswith("=MIN(") for r in range(1, ws_os.max_row + 1))
    ws_py = wb["9_Prior_Years_&_FASTDS_Check"]
    assert "31-Dec-2022" in str(ws_py.cell(6, 1).value)

    # Headless Chrome Audit PDF export (if browser installed)
    if client.get("/api/health").json()["pdf_renderer_available"]:
        r_pdf = client.get("/api/cases/DEMO_API/2026-27/export/pdf")
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b"%PDF-")
        assert len(r_pdf.content) > 20000

    # Roll forward 2026-27 -> 2027-28 (26 open lots, 0 sold)
    r_rf = client.post("/api/cases/DEMO_API/2026-27/roll-forward", json={"to_ay": "2027-28", "actor": "Staff One"})
    assert r_rf.status_code == 200
    rf = r_rf.json()["case"]
    open_txs = [t for t in rf["data"]["transactions"] if t["tx_type"] == "OPENING_SHARES"]
    assert len(open_txs) == 26
    assert all(t["tx_type"] != "SALE" for t in rf["data"]["transactions"])

    # Export portable .zip bundle & re-import with overwrite
    r_zip = client.get("/api/cases/DEMO_API/2026-27/export/bundle")
    assert r_zip.status_code == 200
    r_imp = client.post(
        "/api/cases/import-bundle",
        files={"file": ("bundle.zip", r_zip.content, "application/zip")},
        data={"overwrite": "true"},
    )
    assert r_imp.status_code == 200
    assert r_imp.json()["case"]["client_id"] == "DEMO_API"


def test_fx_force_refresh_atomic_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Confirms Sync FX/OHLC overwrites old cache atomically and rejects corrupt HTML."""
    import io
    import urllib.request
    from core.fx_market import SBIRateStore

    cache = tmp_path / "cache"
    cache.mkdir()
    csv_path = cache / "SBI_REFERENCE_RATES_USD.csv"
    old_body = "DATE,TT BUY,TT SELL,PDF FILE\n2025-01-01 00:00:00,85.00,86.00,\n" + (" " * 80)
    csv_path.write_text(old_body, encoding="utf-8")

    # 1. Corrupt response (e.g. captive portal HTML) MUST keep existing valid cache intact
    class _BadResp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _BadResp(b"<html>login</html>"))
    store = SBIRateStore(cache)
    with pytest.raises(ValueError, match="invalid"):
        store.load_currency("USD", allow_network=True, force_refresh=True)
    assert "85.00" in csv_path.read_text(encoding="utf-8")

    # 2. Valid fresh response replaces old cache cleanly
    new_body = b"DATE,TT BUY,TT SELL,PDF FILE\n2026-12-30 00:00:00,90.10,91.10,\n" + (b" " * 80)
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _BadResp(new_body))
    store.load_currency("USD", allow_network=True, force_refresh=True)
    assert "90.10" in csv_path.read_text(encoding="utf-8")
