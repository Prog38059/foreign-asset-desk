# ForeignAssetDesk

Standalone, on-premise CA office web app for Indian foreign asset and foreign source income compliance:

- **Annual ITR-3 Mode:** `Schedule FA (Tables A2 & A3)`, `Schedule CG` (`Rule 115`, exact calendar-day leap-year-aware `> 24m` rule), `Schedule OS` (`Point 10(i)`), `Schedule FSI / TR / Form 67` (`Rule 128(5)` Average Rate FTC).
- **FAST-DS 2026 Mode:** `31-Mar-2026` valuation (`₹94.6543 / USD` per `FAQ Q.55`), `Cat A / Cat B` checks, `BMA ss. 49/50` `₹20L` movable-asset relief check *(extended deadline: `31 January 2027` — formal gazette notification awaited)*.
- **Strict Adapter Pattern:** `Morgan Stanley at Work / Solium Capital ULC PDF` adapter and `Generic Multi-Purpose Excel Template` adapter are fully isolated behind a single `Decimal`-precision canonical schema.
- **Winman-Style Client-Year Isolation:** Runtime data lives strictly outside this repository inside `..\ForeignAssetDesk_Data\` (`AY_2026-27/`, `AY_2027-28/`), with atomic saves, lock/unlock audit trail, immutable `frozen_rates/`, roll-forward, and portable `.zip` case bundles.

## Phase 1 Quick Test

```powershell
pytest -v
```
