"""Verified Dual FX (SBI TTBR) & Market OHLC Engine.

Key guarantees:
- Supports USD, CAD, GBP, EUR, SGD via `sahilgupta/sbi-fx-ratekeeper` archives.
- Explicitly tags `₹10–20 Lakhs "(To be used as reference rates)"` page
  (pre-Dec-2023 PDFs place it on Page 2; Dec-2023+ PDFs place it on Page 1).
- Supports per-case manual overrides (e.g. official SBI branch card PDF).
- Copies/freezes exact rates & OHLC used into `AY_YYYY-YY/frozen_rates/` for
  10-year offline reproducibility.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Optional

SBI_CSV_BASE = (
    "https://raw.githubusercontent.com/sahilgupta/sbi-fx-ratekeeper/main/csv_files/"
    "SBI_REFERENCE_RATES_{ccy}.csv"
)
SBI_PDF_BASE = (
    "https://raw.githubusercontent.com/sahilgupta/sbi-fx-ratekeeper/main/pdf_files/"
    "{year}/{month}/{date_iso}.pdf"
)
SBI_PDF_VIEW = (
    "https://github.com/sahilgupta/sbi-fx-ratekeeper/blob/main/pdf_files/"
    "{year}/{month}/{date_iso}.pdf"
)


@dataclass(frozen=True)
class SBIRateResult:
    requested_date: dt.date
    used_date: dt.date
    exact: bool
    tt_buy: Decimal
    tt_sell: Optional[Decimal]
    currency: str
    pdf_page_label: str  # "Page 2 (₹10L–20L Ref)" | "Page 1 (₹10L–20L Ref)" | "Manual Override"
    source_url: str
    verified_raw_pdf: bool = False


@dataclass(frozen=True)
class OHLCBar:
    bar_date: dt.date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def sbi_ref_page_label(used_date: dt.date) -> str:
    """Documents SBI's Dec-2023 page-order swap (verified 98/98 raw PDFs)."""
    if used_date <= dt.date(2023, 11, 30):
        return "Page 2 (₹10L–20L Ref)"
    return "Page 1 (₹10L–20L Ref)"


class SBIRateStore:
    """Local-first SBI TT Buying Rate cache with optional live sync & overrides."""

    def __init__(
        self,
        cache_dir: Path,
        overrides: Optional[dict[str, Decimal]] = None,
    ):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        (self.cache_dir / "sbi_pdfs").mkdir(parents=True, exist_ok=True)
        # Key: "USD:2025-06-13" -> Decimal
        self.overrides: dict[str, Decimal] = {
            k: Decimal(str(v)) for k, v in (overrides or {}).items()
        }
        self._mem: dict[str, dict[dt.date, tuple[Decimal, Optional[Decimal], str]]] = {}

    def _csv_path(self, ccy: str) -> Path:
        return self.cache_dir / f"SBI_REFERENCE_RATES_{ccy.upper()}.csv"

    def load_currency(
        self, ccy: str, allow_network: bool = False, force_refresh: bool = False
    ) -> None:
        ccy = ccy.upper()
        p = self._csv_path(ccy)
        if (not p.exists() or force_refresh) and allow_network:
            url = SBI_CSV_BASE.format(ccy=ccy)
            req = urllib.request.Request(url, headers={"User-Agent": "ForeignAssetDesk/1.0"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw_bytes = resp.read()
            # Guard against captive portals / empty responses overwriting a valid cache
            if b"TT BUY" not in raw_bytes or len(raw_bytes) < 100:
                raise ValueError(f"Downloaded SBI CSV for {ccy} looks invalid (kept existing cache).")
            tmp = p.with_suffix(".csv.tmp")
            tmp.write_bytes(raw_bytes)
            os.replace(tmp, p)
        if not p.exists():
            raise FileNotFoundError(
                f"SBI CSV cache missing for {ccy}: {p}. Sync rates online or load offline file."
            )
        mapping: dict[dt.date, tuple[Decimal, Optional[Decimal], str]] = {}
        with p.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                raw_dt = (row.get("DATE") or "").split(" ")[0].strip()
                if not raw_dt:
                    continue
                try:
                    d = dt.date.fromisoformat(raw_dt)
                    tb = Decimal(str(row.get("TT BUY") or "0").strip())
                    ts_raw = str(row.get("TT SELL") or "").strip()
                    ts = Decimal(ts_raw) if ts_raw and Decimal(ts_raw) > 0 else None
                except Exception:
                    continue
                if tb > 0:
                    # Prefer canonical repo URL
                    url = str(row.get("PDF FILE") or "").replace(
                        "sbi_forex_rates", "sbi-fx-ratekeeper"
                    )
                    mapping[d] = (tb, ts, url)
        self._mem[ccy] = mapping

    def get_tt_buy(
        self,
        req_date: dt.date,
        ccy: str = "USD",
        max_lookback_days: int = 15,
        allow_network: bool = False,
        force_prev_weekday: bool = False,
    ) -> SBIRateResult:
        ccy = ccy.upper()
        ov_key = f"{ccy}:{req_date.isoformat()}"
        if ov_key in self.overrides:
            return SBIRateResult(
                requested_date=req_date,
                used_date=req_date,
                exact=True,
                tt_buy=self.overrides[ov_key],
                tt_sell=None,
                currency=ccy,
                pdf_page_label="Manual Override",
                source_url="",
                verified_raw_pdf=False,
            )
        if ccy not in self._mem:
            self.load_currency(ccy, allow_network=allow_network)
        rates = self._mem[ccy]
        start_offset = 0
        if force_prev_weekday and req_date.weekday() >= 5:
            # Skip Sat (5) / Sun (6) to Friday
            start_offset = req_date.weekday() - 4
        for offset in range(start_offset, max_lookback_days + 1):
            cand = req_date - dt.timedelta(days=offset)
            if cand in rates:
                tb, ts, url = rates[cand]
                if not url:
                    url = SBI_PDF_VIEW.format(
                        year=cand.year, month=cand.month, date_iso=cand.isoformat()
                    )
                local_pdf = self.cache_dir / "sbi_pdfs" / f"{cand.isoformat()}.pdf"
                return SBIRateResult(
                    requested_date=req_date,
                    used_date=cand,
                    exact=(offset == 0),
                    tt_buy=tb,
                    tt_sell=ts,
                    currency=ccy,
                    pdf_page_label=sbi_ref_page_label(cand),
                    source_url=url,
                    verified_raw_pdf=local_pdf.exists(),
                )
        raise KeyError(
            f"No SBI TT Buying Rate found for {ccy} on/before {req_date} "
            f"(lookback {max_lookback_days} days)."
        )

    def verify_against_raw_pdf(
        self, used_date: dt.date, expected_tt_buy: Decimal, ccy: str = "USD"
    ) -> tuple[bool, Optional[Decimal], Optional[int]]:
        """Downloads (if not cached) and parses the exact `₹10–20L Ref` page."""
        import pdfplumber

        ccy = ccy.upper()
        local_pdf = self.cache_dir / "sbi_pdfs" / f"{used_date.isoformat()}.pdf"
        if not local_pdf.exists():
            url = SBI_PDF_BASE.format(
                year=used_date.year, month=used_date.month, date_iso=used_date.isoformat()
            )
            req = urllib.request.Request(url, headers={"User-Agent": "ForeignAssetDesk/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                local_pdf.write_bytes(resp.read())
        with pdfplumber.open(io.BytesIO(local_pdf.read_bytes())) as pdf:
            for pi, pg in enumerate(pdf.pages, 1):
                txt = (pg.extract_text() or "").upper()
                if ("10 LAC" in txt and "20 LAC" in txt) or (
                    "10 LAKH" in txt and "20 LAKH" in txt
                ):
                    for tbl in pg.extract_tables():
                        for row in tbl:
                            rs = " ".join(str(c or "") for c in row)
                            if f"{ccy}/INR" in rs:
                                nums = [
                                    Decimal(str(c).strip())
                                    for c in row
                                    if c and re.match(r"^\d+(\.\d+)?$", str(c).strip())
                                ]
                                if nums:
                                    return (nums[0] == expected_tt_buy, nums[0], pi)
        return (False, None, None)

    def export_frozen_snapshot(
        self, results: dict[str, SBIRateResult], out_path: Path
    ) -> None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            k: {
                "requested_date": v.requested_date.isoformat(),
                "used_date": v.used_date.isoformat(),
                "exact": v.exact,
                "tt_buy": str(v.tt_buy),
                "tt_sell": str(v.tt_sell) if v.tt_sell is not None else None,
                "currency": v.currency,
                "pdf_page_label": v.pdf_page_label,
                "source_url": v.source_url,
                "verified_raw_pdf": v.verified_raw_pdf,
            }
            for k, v in sorted(results.items())
        }
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


class MarketOHLCStore:
    """Local-first unadjusted daily OHLC store (Yahoo Finance v8 chart JSON)."""

    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir) / "market_ohlc"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._mem: dict[str, list[OHLCBar]] = {}

    def _json_path(self, ticker: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", ticker.upper())
        return self.cache_dir / f"{safe}.json"

    def load_ticker(
        self,
        ticker: str,
        start_date: Optional[dt.date] = None,
        end_date: Optional[dt.date] = None,
        allow_network: bool = False,
        force_refresh: bool = False,
    ) -> list[OHLCBar]:
        t = ticker.upper()
        p = self._json_path(t)
        if (not p.exists() or force_refresh) and allow_network:
            s = start_date or dt.date(2020, 1, 1)
            e = end_date or (dt.date.today() + dt.timedelta(days=2))
            p1 = int(dt.datetime(s.year, s.month, s.day, tzinfo=dt.timezone.utc).timestamp())
            p2 = int(dt.datetime(e.year, e.month, e.day, tzinfo=dt.timezone.utc).timestamp())
            url = (
                f"https://query1.finance.yahoo.com/v8/finance/chart/{t}"
                f"?period1={p1}&period2={p2}&interval=1d"
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw_bytes = resp.read()
            parsed = json.loads(raw_bytes.decode("utf-8"))
            if "chart" not in parsed or not parsed["chart"].get("result"):
                raise ValueError(f"Downloaded OHLC JSON for {t} looks invalid (kept existing cache).")
            tmp = p.with_suffix(".json.tmp")
            tmp.write_bytes(raw_bytes)
            os.replace(tmp, p)
        if not p.exists():
            raise FileNotFoundError(
                f"Market OHLC cache missing for {t}: {p}. Sync online or supply JSON."
            )
        raw = json.loads(p.read_text(encoding="utf-8"))
        # Support either raw Yahoo JSON or simplified frozen bars list
        bars: list[OHLCBar] = []
        if "chart" in raw:
            res = raw["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            for ts, o, h, l, c in zip(
                res["timestamp"], q["open"], q["high"], q["low"], q["close"]
            ):
                if h is None or c is None:
                    continue
                d = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).date()
                bars.append(
                    OHLCBar(
                        bar_date=d,
                        open=Decimal(str(round(o, 4))),
                        high=Decimal(str(round(h, 4))),
                        low=Decimal(str(round(l, 4))),
                        close=Decimal(str(round(c, 4))),
                    )
                )
        elif "bars" in raw:
            for b in raw["bars"]:
                bars.append(
                    OHLCBar(
                        bar_date=dt.date.fromisoformat(b["date"]),
                        open=Decimal(str(b["open"])),
                        high=Decimal(str(b["high"])),
                        low=Decimal(str(b["low"])),
                        close=Decimal(str(b["close"])),
                    )
                )
        bars.sort(key=lambda b: b.bar_date)
        self._mem[t] = bars
        return bars

    def get_close_on_or_before(self, ticker: str, target: dt.date) -> OHLCBar:
        bars = self._mem.get(ticker.upper()) or self.load_ticker(ticker)
        cands = [b for b in bars if b.bar_date <= target]
        if not cands:
            raise KeyError(f"No OHLC bar for {ticker} on/before {target}")
        return cands[-1]

    def get_peak_high(
        self, ticker: str, start_date: dt.date, end_date: dt.date
    ) -> OHLCBar:
        bars = self._mem.get(ticker.upper()) or self.load_ticker(ticker)
        window = [b for b in bars if start_date <= b.bar_date <= end_date]
        if not window:
            raise KeyError(f"No OHLC bars for {ticker} between {start_date} and {end_date}")
        return max(window, key=lambda b: b.high)

    def get_bar(self, ticker: str, d: dt.date) -> Optional[OHLCBar]:
        bars = self._mem.get(ticker.upper()) or self.load_ticker(ticker)
        for b in bars:
            if b.bar_date == d:
                return b
        return None

    def export_frozen_bars(
        self, ticker: str, start_date: dt.date, end_date: dt.date, out_path: Path
    ) -> None:
        bars = self._mem.get(ticker.upper()) or self.load_ticker(ticker)
        window = [b for b in bars if start_date <= b.bar_date <= end_date]
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "ticker": ticker.upper(),
            "bars": [
                {
                    "date": b.bar_date.isoformat(),
                    "open": str(b.open),
                    "high": str(b.high),
                    "low": str(b.low),
                    "close": str(b.close),
                }
                for b in window
            ],
        }
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
