# Office LAN Setup, Multi-Staff Usage & Backup Guide

## 1. Host PC Setup (Your Always-On Windows PC)

### Recommended — No CMD Window (Option A + B)
1. **Start silently anytime:** Double-click **`Start_App_Silent.vbs`** — runs completely hidden in the background with **no CMD window**, logs output to `..\ForeignAssetDesk_Data\logs\server.log`, and opens `http://localhost:8050`. *(Double-clicking again safely reuses the running server instead of crashing.)*
2. **Stop cleanly anytime:** Double-click **`Stop_App.bat`** (needed before pulling code updates or changing ports).
3. **Auto-start after PC restart (Windows Task Scheduler, built-in):**
   ```powershell
   cd D:\Applications_Github\Google_Antigravity\ForeignAssetDesk
   .\Setup_AutoStart_Task.ps1             # Auto-starts silently at logon (no Admin needed)
   # Or, in Admin PowerShell for pre-login startup:
   .\Setup_AutoStart_Task.ps1 -AtStartup
   # To uninstall later:
   .\Setup_AutoStart_Task.ps1 -Remove
   ```
   Logs appear in `D:\Applications_Github\Google_Antigravity\ForeignAssetDesk_Data\logs\server.log`.

### Troubleshooting Mode (Visible CMD Window)
- Double-click **`Start_App.bat`** to see live console output, your **This PC** (`http://localhost:8050`) and **Office LAN** (`http://192.168.x.x:8050`) URLs, and stop with `Ctrl+C`.

### Firewall Rule (One-Time, If Staff PCs Cannot Connect)
- If staff PCs on the same office Wi-Fi/Ethernet cannot open `http://<HOST-PC-IP>:8050`, right-click PowerShell → **Run as Administrator** once and execute:
  ```powershell
  cd D:\Applications_Github\Google_Antigravity\ForeignAssetDesk
  .\Setup_Firewall_LAN.ps1
  ```
  This allows inbound TCP port `8050` on the **Private** Windows Firewall profile only (never Public Wi-Fi).
- To use a custom port (e.g. `8060`): run `.\Setup_AutoStart_Task.ps1 -Port 8060` or `wscript Start_App_Silent.vbs /port:8060`.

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
