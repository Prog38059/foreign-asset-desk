# Office LAN Setup, Multi-Staff Usage & Backup Guide

## 1. Host PC Setup (Your Always-On Windows PC)
1. Double-click **`Start_App.bat`** inside `D:\Applications_Github\Google_Antigravity\ForeignAssetDesk\`.
2. A console window opens showing:
   - **This PC:** `http://localhost:8050`
   - **Office LAN:** `http://192.168.x.x:8050` *(share this URL with staff PCs)*
   - **Data Folder:** `D:\Applications_Github\Google_Antigravity\ForeignAssetDesk_Data` *(strictly outside Git)*
3. If staff PCs on the same office Wi-Fi/Ethernet cannot open the LAN URL, right-click PowerShell → **Run as Administrator** once and execute:
   ```powershell
   cd D:\Applications_Github\Google_Antigravity\ForeignAssetDesk
   .\Setup_Firewall_LAN.ps1
   ```
   This allows inbound TCP port `8050` on the **Private** Windows Firewall profile only (never Public Wi-Fi).
4. Optional: To change port (if `8050` ever conflicts with another tool), run:
   ```bat
   set PORT=8060
   Start_App.bat
   ```

## 2. How Multiple Staff PCs Work Simultaneously
- Each staff member's browser opens its **own independent session** — opening Client A on PC #1 never overwrites Client B on PC #2.
- If two people accidentally open the **exact same client-year** at the same time and both click **Save Changes**, optimistic version locking (`409 Conflict`) prevents silent overwrites and tells the second person to refresh first.
- Once a CA/Partner clicks **Finalize & Lock**, the file becomes **read-only** (`423 Locked`) so no colleague can alter figures by mistake. Unlocking requires entering a **mandatory audit reason**, which is permanently appended to the case Audit Log.
- **1-Click Copy for Winman** works even on plain `http://192.168.x.x:8050` LAN URLs via a built-in HTTP clipboard fallback.

## 3. Data Storage & Backups (`ForeignAssetDesk_Data\`)
```
ForeignAssetDesk_Data\
  index.sqlite              <- Fast dashboard index (WAL mode)
  settings.json             <- Optional CA letterhead toggles & staff list
  shared_cache\             <- Public SBI reference CSVs & NYSE OHLC bars
  clients\<CLIENT_ID>\
    AY_2026-27\
      case.json             <- Complete isolated client-year working file
      source_docs\          <- Original broker PDF / Generic Excel
      frozen_rates\         <- Immutable SBI & OHLC snapshot (10-yr audit proof)
      history\              <- v0001.json, v0002.json, ..._LOCKED.json
      exports\              <- 9-Tab Excel, Audit PDF, portable .zip bundles
```
- **Daily/Weekly Backup:** Simply copy the entire `ForeignAssetDesk_Data\` folder to OneDrive/Google Drive/external HDD (or export individual portable `.zip` bundles with SHA-256 checksums right inside each client file).
- **Never commit `ForeignAssetDesk_Data\` to GitHub.** The repo `.gitignore` strictly blocks `*_Data/`, `*.pdf`, `*.xlsx`, `*.sqlite*`, and `settings.json`.

## 4. Customizing CA Branding (Optional)
Open **Settings & Branding** in the top navigation bar:
- **Toggle 1 — Show CA Branding on Audit PDF:** `OFF` = clean neutral header; `ON` = full letterhead.
- **Toggle 2 — Practice Type:** `Proprietorship` (`Proprietor Name + M. No.`) vs. `Firm / LLP` (`Firm Name + FRN + Partners`).
- **Toggle 3 — Auto WP Reference IDs:** Automatic sequential tags (e.g. `FA/2026-27/001`).
- **Staff Names:** Comma-separated names populate the `Prepared By` / `Reviewed By` suggestions on every client file.
