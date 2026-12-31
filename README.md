# ForeignAssetDesk

Standalone, on-premise CA office web application for Indian foreign asset and foreign source income compliance — **100% deterministic `Decimal` arithmetic, zero external CDNs, and zero client PII in Git.**

## Key Features
- **Annual ITR-3 Mode:** `Schedule FA (Tables A2 & A3)`, `Schedule CG` (`Rule 115`, exact leap-year calendar-day `> 24m` rule), `Schedule OS` (`Point 10(i)`), `Schedule FSI / TR / Form 67` (`Rule 128(5)` Average Tax Rate FTC).
- **FAST-DS Scheme 2026 Mode:** `31-Mar-2026` valuation (`₹94.6543 / USD` per `CBDT Supplementary FAQ Q.55`), `Category A / B` eligibility checks, and `BMA ss. 49/50` `₹20L` movable-asset relief calculator *(extended deadline: `31-Jan-2027` — verify formal CBDT gazette notification amending `Notif. 114/2026`)*.
- **Strict Broker Adapters:** Isolated **Morgan Stanley at Work / Solium Capital ULC PDF** parser and **Generic Multi-Purpose Excel Template** (Fidelity, Schwab, E\*TRADE, IBKR, RSU vests, ESPP, DRIP, stock splits).
- **5 Hard Reconciliation Gates (+ Empty Guard):** Blocks Winman copy, Excel/PDF exports, and Finalize & Lock whenever Units (`G1`), Book Value (`G2`), Cash Ledger (`G3`), Dividend/WHT (`G4`), or Sale Proceeds (`G5`) fail.
- **Winman-Style Client-Year Storage & Exports:** Isolated `AY_YYYY-YY/` folders strictly outside Git inside `..\ForeignAssetDesk_Data\`, optimistic version locking (`409`), Finalize & Lock (`423`), mandatory unlock audit reason, one-click `Roll Forward` (excludes sold lots automatically), SHA-256 verified `.zip` bundles, **1-click "Copy for Winman"** TSV packs, **9-tab formula-linked Excel**, and **printable A4 Audit Working Paper PDF** with optional CA Proprietorship / Firm LLP branding toggles.
- **Built-in Visual Guide:** Real anonymized app screenshots embedded inside the **Visual Guide** tab.

## Quick Start (Windows Office Host PC)
1. **Silent Mode (NO CMD window):** Double-click **`Start_App_Silent.vbs`** *(logs to `..\ForeignAssetDesk_Data\logs\server.log`)*. Stop anytime with **`Stop_App.bat`**.
2. **Auto-start after reboot:** Run `.\Setup_AutoStart_Task.ps1` once (registers a hidden Windows Task Scheduler entry; remove anytime with `-Remove`).
3. **Troubleshooting Mode (visible CMD):** Double-click **`Start_App.bat`**.
4. Optional one-time firewall rule for Private office LAN access: see [OFFICE_SETUP.md](OFFICE_SETUP.md).

## Running Automated Tests (100% Offline, Zero PII)
```powershell
python -m pytest -v
```

## Architecture
```
ForeignAssetDesk\
  app\main.py               # Stateless FastAPI backend (multi-staff LAN safe)
  app\static\               # Offline HTML/CSS/JS UI + Visual Guide screenshots
  core\schema.py            # Canonical Pydantic v2 Decimal schema
  core\rules_registry.py    # AY-versioned Indian statutory rules (2026-27 / 2027-28)
  core\fx_market.py         # Dual SBI TTBR (Dec-2023 P1/P2 swap aware) & OHLC store
  core\ledger.py            # Pure Decimal FIFO + split + RSU lot engine
  core\reconcile.py         # G0 + 5 Hard Reconciliation Gates
  core\itr3_engine.py       # CY Schedule FA + FY CG/OS/FSI/Form 67 engine
  core\fastds_engine.py     # FAST-DS 2026 & BMA ₹20L movable-asset relief
  core\storage.py           # Atomic JSON store, SQLite index, locks, roll-forward, .zip
  core\adapters\            # Solium/MS PDF & Generic Excel adapters
  core\exporters\           # Winman TSV, 9-Tab Excel, Audit Working Paper HTML/PDF
  tests\                    # Offline Golden Tests + Phase 2 API/Exporter E2E tests
```
