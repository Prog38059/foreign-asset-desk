"""Background-safe server runner for ForeignAssetDesk (pythonw / silent launch).

Guarantees:
- Never crashes under pythonw.exe (redirects stdout/stderr to logs/server.log).
- Idempotent: exits cleanly with code 0 if the port is already serving.
- Writes logs/server.pid on start and removes it cleanly on exit.
"""
from __future__ import annotations

import atexit
import datetime as dt
import logging
import os
import socket
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_ROOT))


def _port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main() -> int:
    port = int(os.environ.get("PORT", "8050"))
    data_root = Path(
        os.environ.get("FOREIGN_ASSET_DATA_ROOT", str(APP_ROOT.parent / "ForeignAssetDesk_Data"))
    )
    os.environ["FOREIGN_ASSET_DATA_ROOT"] = str(data_root)

    log_dir = data_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "server.log"
    pid_path = log_dir / "server.pid"

    # Open append log immediately (fixes pythonw.exe where stdout/stderr are None)
    log_fh = log_path.open("a", encoding="utf-8", buffering=1)
    sys.stdout = log_fh
    sys.stderr = log_fh

    ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if _port_open(port):
        log_fh.write(f"[{ts}] ForeignAssetDesk already running on port {port}; skipping duplicate launch.\n")
        return 0

    pid_path.write_text(str(os.getpid()), encoding="utf-8")

    def _cleanup() -> None:
        try:
            if pid_path.exists() and pid_path.read_text(encoding="utf-8").strip() == str(os.getpid()):
                pid_path.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            log_fh.write(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] ForeignAssetDesk stopped (PID {os.getpid()}).\n")
            log_fh.flush()
        except Exception:
            pass

    atexit.register(_cleanup)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=log_fh,
        force=True,
    )
    log_fh.write(
        f"[{ts}] Starting ForeignAssetDesk on 0.0.0.0:{port} (PID {os.getpid()}, data_root={data_root})\n"
    )

    import uvicorn

    # log_config=None prevents uvicorn from calling isatty() on missing console handles
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=port,
        use_colors=False,
        log_config=None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
