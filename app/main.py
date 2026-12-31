"""ForeignAssetDesk — Standalone On-Premise CA Office Web App (FastAPI).

Multi-staff architecture:
- Runs on one always-on office Windows PC (default 0.0.0.0:8050).
- Zero server-side "active client" global state: every staff browser tab is
  100% independent and addressed explicitly by /cases/{client_id}/{ay}.
- All client files stay strictly outside Git in ForeignAssetDesk_Data/.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core.adapters.generic_excel import generate_generic_template, parse_generic_excel
from core.adapters.solium_ms_pdf import parse_solium_ms_pdf
from core.exporters.audit_pdf import _find_browser, export_audit_pdf, render_audit_html
from core.exporters.excel_workbook import export_excel_workbook
from core.exporters.winman_tsv import build_all_winman_packs
from core.fastds_engine import compute_fastds_2026
from core.fx_market import MarketOHLCStore, SBIRateStore
from core.itr3_engine import compute_itr3
from core.ledger import r0
from core.reconcile import run_reconciliation_gates
from core.rules_registry import RULES_REGISTRY, get_rules
from core.schema import (
    BrandingSettings,
    CanonicalCaseData,
    CanonicalTransaction,
    CaseFile,
    CaseStatus,
    EntityProfile,
    PlanBucket,
    TxType,
)
from core.storage import CaseLockedError, CaseStore, VersionConflictError

APP_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_ROOT = APP_ROOT.parent / "ForeignAssetDesk_Data"
DATA_ROOT = Path(os.environ.get("FOREIGN_ASSET_DATA_ROOT", str(DEFAULT_DATA_ROOT)))
STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="ForeignAssetDesk", version="2.0.0")
store = CaseStore(DATA_ROOT)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _clean_json(obj: Any) -> Any:
    """Converts Decimal/date/datetime/dataclass objects into clean JSON values."""
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): _clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean_json(v) for v in obj]
    if hasattr(obj, "__dataclass_fields__"):
        return {k: _clean_json(v) for k, v in asdict(obj).items()}
    return obj


def _safe_filename(name: str) -> str:
    base = Path(name).name
    return re.sub(r"[^A-Za-z0-9._-]+", "_", base) or "upload.bin"


def _compute_case_bundle(cf: CaseFile, freeze_rates: bool = False) -> dict[str, Any]:
    recon = run_reconciliation_gates(cf.data)
    sbi = SBIRateStore(store.shared_cache, overrides=cf.sbi_overrides)
    ohlc = MarketOHLCStore(store.shared_cache)
    comp = None
    fastds = None
    compute_error = ""
    if recon.all_passed:
        try:
            comp = compute_itr3(
                cf.data,
                cf.assessment_year,
                sbi,
                ohlc,
                average_tax_rate_pct=cf.average_tax_rate_pct,
                use_prev_weekday_for_rule115_if_sat=cf.use_prev_weekday_for_rule115_if_sat,
                floor_peak_at_sale=cf.use_exact_peak_floor_sale,
            )
            if freeze_rates:
                fdir = store.case_dir(cf.client_id, cf.assessment_year) / "frozen_rates"
                sbi.export_frozen_snapshot(comp.sbi_used, fdir / "sbi_snapshot.json")
                if cf.data.entity.ticker:
                    rules = get_rules(cf.assessment_year)
                    ohlc.export_frozen_bars(
                        cf.data.entity.ticker,
                        min(cf.data.controls.statement_start, rules.cy_start),
                        max(cf.data.controls.statement_end, rules.fy_end),
                        fdir / f"{cf.data.entity.ticker.upper()}_bars.json",
                    )
        except Exception as exc:
            compute_error = str(exc)
        try:
            if cf.assessment_year == "2026-27" and cf.data.entity.ticker:
                fastds = compute_fastds_2026(
                    cf.data,
                    ohlc,
                    other_foreign_movable_assets_inr=cf.other_foreign_movable_assets_inr,
                )
        except Exception as exc:
            if not compute_error:
                compute_error = f"FAST-DS note: {exc}"
    return {
        "case": cf,
        "recon": recon,
        "comp": comp,
        "fastds": fastds,
        "sbi": sbi,
        "ohlc": ohlc,
        "compute_error": compute_error,
    }


def _case_api_payload(cf: CaseFile) -> dict[str, Any]:
    bundle = _compute_case_bundle(cf)
    recon = bundle["recon"]
    comp = bundle["comp"]
    fastds = bundle["fastds"]
    winman = build_all_winman_packs(cf, comp) if comp else None
    comp_out = None
    if comp:
        fx_bridge = comp.a3_sale_inr - (comp.ltcg_fvc_inr + comp.stcg_fvc_inr)
        comp_out = {
            "assessment_year": comp.assessment_year,
            "rules": _clean_json(comp.rules),
            "sold_units": f"{comp.sold_units:.6f}",
            "held_units": f"{comp.held_units:.6f}",
            "sold_bv_ccy": f"{comp.sold_bv_ccy:.2f}",
            "held_bv_ccy": f"{comp.held_bv_ccy:.2f}",
            "a3_init_inr": f"{comp.a3_init_inr:.2f}",
            "a3_peak_inr": f"{comp.a3_peak_inr:.2f}",
            "a3_peak_winman_inr": f"{sum((g.peak_inr_winman for g in comp.a3_grouped), Decimal('0')):.2f}",
            "a3_peak_winman_rounded": str(int(sum((r0(g.peak_inr_winman) for g in comp.a3_grouped), Decimal("0")))),
            "a3_close_inr": f"{comp.a3_close_inr:.2f}",
            "a3_div_inr": f"{comp.a3_div_inr:.2f}",
            "a3_sale_inr": f"{comp.a3_sale_inr:.2f}",
            "a3_grouped": _clean_json(comp.a3_grouped),
            "a3_lots": _clean_json(comp.a3_lots),
            "a2": _clean_json(comp.a2),
            "cg_lots": _clean_json(comp.cg_lots),
            "ltcg_lots_count": comp.ltcg_lots_count,
            "stcg_lots_count": comp.stcg_lots_count,
            "ltcg_fvc_inr": f"{comp.ltcg_fvc_inr:.2f}",
            "ltcg_cost_inr": f"{comp.ltcg_cost_inr:.2f}",
            "ltcg_gain_inr": f"{comp.ltcg_gain_inr:.2f}",
            "stcg_fvc_inr": f"{comp.stcg_fvc_inr:.2f}",
            "stcg_cost_inr": f"{comp.stcg_cost_inr:.2f}",
            "stcg_gain_inr": f"{comp.stcg_gain_inr:.2f}",
            "total_cg_gain_inr": f"{(comp.ltcg_gain_inr + comp.stcg_gain_inr):.2f}",
            "cross_schedule_fx_diff": f"{fx_bridge:.2f}",
            "dividends_all": _clean_json(comp.dividends_all),
            "fy_os_gross_ccy": f"{comp.fy_os_gross_ccy:.2f}",
            "fy_os_gross_inr": f"{comp.fy_os_gross_inr:.2f}",
            "fy_os_wht_ccy": f"{comp.fy_os_wht_ccy:.2f}",
            "fy_os_wht_inr": f"{comp.fy_os_wht_inr:.2f}",
            "ftc_tax_payable_india_inr": str(int(comp.ftc_tax_payable_india_inr)) if comp.ftc_tax_payable_india_inr is not None else None,
            "ftc_relief_inr": str(int(comp.ftc_relief_inr)) if comp.ftc_relief_inr is not None else None,
            "sbi_used": _clean_json(comp.sbi_used),
            "warnings": comp.warnings,
        }
    return {
        "case": cf.model_dump(mode="json"),
        "reconciliation": {
            "all_passed": recon.all_passed,
            "gates": _clean_json(recon.gates),
        },
        "computation": comp_out,
        "fastds": _clean_json(fastds) if fastds else None,
        "winman": winman,
        "compute_error": bundle["compute_error"],
    }


@app.middleware("http")
async def _security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


@app.get("/", response_class=HTMLResponse)
def index_page():
    html_file = STATIC_DIR / "index.html"
    if not html_file.exists():
        return HTMLResponse("<h1>ForeignAssetDesk UI missing</h1>", status_code=500)
    return HTMLResponse(html_file.read_text(encoding="utf-8"))


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "data_root": str(store.root),
        "assessment_years": sorted(RULES_REGISTRY.keys()),
        "pdf_renderer_available": bool(_find_browser()),
        "cached_sbi_files": sorted(p.name for p in store.shared_cache.glob("SBI_REFERENCE_RATES_*.csv")),
        "cached_tickers": sorted(p.stem for p in (store.shared_cache / "market_ohlc").glob("*.json")),
    }


@app.get("/api/settings")
def get_settings():
    return store.load_settings().model_dump(mode="json")


@app.put("/api/settings")
def update_settings(bs: BrandingSettings):
    saved = store.save_settings(bs)
    return saved.model_dump(mode="json")


@app.get("/api/cases")
def list_cases():
    return {"cases": store.list_cases()}


@app.get("/api/cases/template.xlsx")
def download_generic_template():
    out = Path(tempfile.gettempdir()) / "ForeignAssetDesk_Generic_Template.xlsx"
    generate_generic_template(out, sample_data=None)
    return FileResponse(
        path=str(out),
        filename="ForeignAssetDesk_Generic_Template.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.post("/api/cases/upload")
async def upload_and_create_case(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    client_label: str = Form(...),
    assessment_year: str = Form("2026-27"),
    adapter: str = Form("auto"),
    prepared_by: str = Form(""),
    ticker_override: str = Form(""),
):
    safe_name = _safe_filename(file.filename or "statement.pdf")
    ext = Path(safe_name).suffix.lower()
    raw = await file.read()
    if not raw:
        raise HTTPException(400, "Uploaded file is empty.")

    with tempfile.NamedTemporaryFile(delete=False, suffix=ext) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        try:
            use_adapter = adapter
            if use_adapter == "auto":
                use_adapter = "solium_ms_pdf" if ext == ".pdf" else "generic_excel"
            if use_adapter == "solium_ms_pdf":
                overrides = {"ticker": ticker_override.strip().upper()} if ticker_override.strip() else None
                data = parse_solium_ms_pdf(tmp_path, entity_overrides=overrides)
            elif use_adapter == "generic_excel":
                data = parse_generic_excel(tmp_path)
            else:
                raise HTTPException(400, f"Unsupported adapter: {use_adapter}")
        except ValueError as exc:
            raise HTTPException(400, f"Parse error: {exc}")

        try:
            cf = store.create_case(
                client_id=client_id.strip(),
                client_label=client_label.strip(),
                assessment_year=assessment_year.strip(),
                data=data,
                source_file=tmp_path,
                prepared_by=prepared_by.strip(),
            )
        except FileExistsError as exc:
            raise HTTPException(409, str(exc))
        except KeyError as exc:
            raise HTTPException(400, str(exc))

        # Rename saved source doc to original sanitized filename if different
        src_dir = store.case_dir(cf.client_id, cf.assessment_year) / "source_docs"
        saved_tmp = src_dir / tmp_path.name
        final_src = src_dir / safe_name
        if saved_tmp.exists():
            saved_tmp.replace(final_src)
            cf.source_filename = safe_name
            cf = store.save_case(cf, expected_version=cf.version, actor=prepared_by.strip())

        _compute_case_bundle(cf, freeze_rates=True)
        return _case_api_payload(cf)
    finally:
        tmp_path.unlink(missing_ok=True)


@app.post("/api/cases/import-bundle")
async def import_case_bundle(
    file: UploadFile = File(...),
    overwrite: bool = Form(False),
):
    raw = await file.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        cf = store.import_bundle(tmp_path, overwrite=overwrite)
        return _case_api_payload(cf)
    except FileExistsError as exc:
        raise HTTPException(409, str(exc))
    except Exception as exc:
        raise HTTPException(400, str(exc))
    finally:
        tmp_path.unlink(missing_ok=True)


@app.get("/api/cases/{client_id}/{ay}")
def get_case(client_id: str, ay: str):
    try:
        cf = store.load_case(client_id, ay)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    return _case_api_payload(cf)


class SaveCaseRequest(BaseModel):
    expected_version: int
    actor: str = ""
    client_label: Optional[str] = None
    prepared_by: Optional[str] = None
    reviewed_by: Optional[str] = None
    residential_status: Optional[str] = None
    tax_regime: Optional[str] = None
    average_tax_rate_pct: Optional[str] = None
    other_foreign_movable_assets_inr: Optional[str] = None
    use_prev_weekday_for_rule115_if_sat: Optional[bool] = None
    use_exact_peak_floor_sale: Optional[bool] = None
    sbi_overrides: Optional[dict[str, str]] = None
    reviewer_notes: Optional[str] = None
    entity: Optional[dict[str, Any]] = None
    transactions: Optional[list[dict[str, Any]]] = None
    controls: Optional[dict[str, Any]] = None


@app.put("/api/cases/{client_id}/{ay}")
def save_case(client_id: str, ay: str, req: SaveCaseRequest):
    try:
        cf = store.load_case(client_id, ay)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))

    if req.client_label is not None:
        cf.client_label = req.client_label
    if req.prepared_by is not None:
        cf.prepared_by = req.prepared_by
    if req.reviewed_by is not None:
        cf.reviewed_by = req.reviewed_by
    if req.residential_status is not None:
        cf.residential_status = req.residential_status
    if req.tax_regime is not None:
        cf.tax_regime = req.tax_regime
    if req.average_tax_rate_pct is not None:
        raw_r = req.average_tax_rate_pct.strip()
        cf.average_tax_rate_pct = Decimal(raw_r) if raw_r else None
    if req.other_foreign_movable_assets_inr is not None:
        raw_o = req.other_foreign_movable_assets_inr.strip() or "0"
        cf.other_foreign_movable_assets_inr = Decimal(raw_o.replace(",", ""))
    if req.use_prev_weekday_for_rule115_if_sat is not None:
        cf.use_prev_weekday_for_rule115_if_sat = req.use_prev_weekday_for_rule115_if_sat
    if req.use_exact_peak_floor_sale is not None:
        cf.use_exact_peak_floor_sale = req.use_exact_peak_floor_sale
    if req.sbi_overrides is not None:
        cf.sbi_overrides = {
            k.strip().upper(): Decimal(str(v).strip())
            for k, v in req.sbi_overrides.items()
            if str(v).strip()
        }
    if req.reviewer_notes is not None:
        cf.reviewer_notes = req.reviewer_notes.strip()
    if req.entity is not None:
        cf.data.entity = EntityProfile.model_validate(req.entity)
    if req.transactions is not None:
        cf.data.transactions = [CanonicalTransaction.model_validate(t) for t in req.transactions]
    if req.controls is not None:
        from core.schema import StatementControlTotals
        cf.data.controls = StatementControlTotals.model_validate(req.controls)

    try:
        saved = store.save_case(cf, expected_version=req.expected_version, actor=req.actor)
    except CaseLockedError as exc:
        raise HTTPException(423, str(exc))
    except VersionConflictError as exc:
        raise HTTPException(409, str(exc))
    return _case_api_payload(saved)


class ActorBody(BaseModel):
    actor: str = ""


class UnlockBody(BaseModel):
    actor: str = ""
    reason: str


@app.post("/api/cases/{client_id}/{ay}/lock")
def lock_case(client_id: str, ay: str, body: ActorBody):
    try:
        cf = store.load_case(client_id, ay)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    recon = run_reconciliation_gates(cf.data)
    if not recon.all_passed:
        raise HTTPException(
            400,
            "Cannot lock while blocking reconciliation gates fail: "
            + ", ".join(g.code for g in recon.blocking_failures),
        )
    _compute_case_bundle(cf, freeze_rates=True)
    locked = store.lock_case(client_id, ay, actor=body.actor)
    return _case_api_payload(locked)


@app.post("/api/cases/{client_id}/{ay}/unlock")
def unlock_case(client_id: str, ay: str, body: UnlockBody):
    try:
        unlocked = store.unlock_case(client_id, ay, actor=body.actor, reason=body.reason)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return _case_api_payload(unlocked)


class RollForwardBody(BaseModel):
    to_ay: str
    actor: str = ""


@app.post("/api/cases/{client_id}/{ay}/roll-forward")
def roll_forward_case(client_id: str, ay: str, body: RollForwardBody):
    try:
        nxt = store.roll_forward(client_id, ay, body.to_ay, actor=body.actor)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    except FileExistsError as exc:
        raise HTTPException(409, str(exc))
    except KeyError as exc:
        raise HTTPException(400, str(exc))
    return _case_api_payload(nxt)


@app.post("/api/cases/{client_id}/{ay}/sync-rates")
def sync_rates(client_id: str, ay: str):
    try:
        cf = store.load_case(client_id, ay)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    ccy = cf.data.entity.quote_currency.value
    ticker = cf.data.entity.ticker.upper()
    sbi = SBIRateStore(store.shared_cache, overrides=cf.sbi_overrides)
    ohlc = MarketOHLCStore(store.shared_cache)
    status = {}
    try:
        sbi.load_currency(ccy, allow_network=True, force_refresh=True)
        status["sbi"] = f"{ccy} refreshed"
    except Exception as exc:
        status["sbi_error"] = str(exc)
    if ticker:
        try:
            bars = ohlc.load_ticker(ticker, allow_network=True, force_refresh=True)
            status["ohlc"] = f"{ticker}: {len(bars)} bars refreshed"
        except Exception as exc:
            status["ohlc_error"] = str(exc)
    payload = _case_api_payload(cf)
    payload["sync_status"] = status
    return payload


@app.get("/api/cases/{client_id}/{ay}/export/excel")
def export_excel(client_id: str, ay: str):
    try:
        cf = store.load_case(client_id, ay)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    bundle = _compute_case_bundle(cf)
    if not bundle["recon"].all_passed or not bundle["comp"]:
        raise HTTPException(400, "Export blocked: fix failing Reconciliation Gates first.")
    out = store.case_dir(client_id, ay) / "exports" / f"{client_id}_AY{ay}_ForeignAssets.xlsx"
    export_excel_workbook(
        cf,
        bundle["comp"],
        bundle["recon"],
        bundle["fastds"],
        out,
        sbi_store=bundle["sbi"],
        ohlc_store=bundle["ohlc"],
    )
    return FileResponse(
        path=str(out),
        filename=out.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/api/cases/{client_id}/{ay}/export/html", response_class=HTMLResponse)
def export_html(client_id: str, ay: str):
    try:
        cf = store.load_case(client_id, ay)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    bundle = _compute_case_bundle(cf)
    if not bundle["comp"]:
        raise HTTPException(400, "Fix failing Reconciliation Gates before generating working paper.")
    branding = store.load_settings()
    return HTMLResponse(
        render_audit_html(
            cf,
            bundle["comp"],
            bundle["recon"],
            bundle["fastds"],
            branding,
            sbi_store=bundle["sbi"],
            ohlc_store=bundle["ohlc"],
        )
    )


@app.get("/api/cases/{client_id}/{ay}/export/pdf")
def export_pdf(client_id: str, ay: str):
    try:
        cf = store.load_case(client_id, ay)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    bundle = _compute_case_bundle(cf)
    if not bundle["comp"]:
        raise HTTPException(400, "Fix failing Reconciliation Gates before generating PDF.")
    branding = store.load_settings()
    out = store.case_dir(client_id, ay) / "exports" / f"{client_id}_AY{ay}_Audit_Working_Paper.pdf"
    try:
        export_audit_pdf(
            cf,
            bundle["comp"],
            bundle["recon"],
            bundle["fastds"],
            branding,
            out,
            sbi_store=bundle["sbi"],
            ohlc_store=bundle["ohlc"],
        )
    except RuntimeError as exc:
        raise HTTPException(500, str(exc))
    return FileResponse(path=str(out), filename=out.name, media_type="application/pdf")


@app.get("/api/cases/{client_id}/{ay}/export/bundle")
def export_bundle(client_id: str, ay: str):
    try:
        out = store.case_dir(client_id, ay) / "exports" / f"{client_id}_AY{ay}_Bundle.zip"
        store.export_bundle(client_id, ay, out)
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc))
    return FileResponse(path=str(out), filename=out.name, media_type="application/zip")


@app.get("/api/meta/enums")
def meta_enums():
    return {
        "tx_types": [t.value for t in TxType],
        "plan_buckets": [b.value for b in PlanBucket],
        "currencies": ["USD", "CAD", "GBP", "EUR", "SGD"],
        "assessment_years": sorted(RULES_REGISTRY.keys()),
    }
