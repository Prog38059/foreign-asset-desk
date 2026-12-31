"""Winman-style per-client-year storage, atomic writes, locks, roll-forward & .zip bundles.

Layout under `data_root` (strictly OUTSIDE Git repo!):
  data_root/
    index.sqlite              <- Central dashboard index (WAL mode)
    settings.json             <- CA branding toggles (Proprietorship / Firm)
    shared_cache/             <- SBI CSVs, raw PDFs, OHLC JSON
    clients/{client_id}/
      AY_{ay}/
        case.json             <- Complete isolated client-year snapshot
        source_docs/          <- Uploaded broker PDF / generic Excel
        frozen_rates/         <- Immutable SBI & OHLC snapshot for 10-yr audit
        history/              <- Undo snapshots (v0001.json, v0002.json, ...)
        exports/              <- Excel, Winman TSV, Audit Working Paper PDF
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Optional

from core.ledger import build_fifo_ledger
from core.rules_registry import get_rules
from core.schema import (
    AuditLogEntry,
    BrandingSettings,
    CanonicalCaseData,
    CanonicalTransaction,
    CaseFile,
    CaseStatus,
    StatementControlTotals,
    TxType,
)


class VersionConflictError(RuntimeError):
    """Raised when saving a stale case version (two-tab collision guard)."""


class CaseLockedError(RuntimeError):
    """Raised when attempting to modify a finalized/locked client-year file."""


def _safe_slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", s.strip()).strip("_") or "client"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class CaseStore:
    def __init__(self, data_root: Path):
        self.root = Path(data_root)
        self.clients_dir = self.root / "clients"
        self.shared_cache = self.root / "shared_cache"
        self.settings_path = self.root / "settings.json"
        self.db_path = self.root / "index.sqlite"
        self.clients_dir.mkdir(parents=True, exist_ok=True)
        self.shared_cache.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL;")
        c.execute("PRAGMA busy_timeout=5000;")
        return c

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS cases (
                    client_id TEXT NOT NULL,
                    assessment_year TEXT NOT NULL,
                    client_label TEXT NOT NULL,
                    issuer_name TEXT,
                    custodian_name TEXT,
                    account_number TEXT,
                    wp_ref TEXT,
                    status TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    prepared_by TEXT,
                    reviewed_by TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (client_id, assessment_year)
                )
                """
            )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS counters (
                    key TEXT PRIMARY KEY,
                    value INTEGER NOT NULL
                )
                """
            )

    def case_dir(self, client_id: str, ay: str) -> Path:
        return self.clients_dir / _safe_slug(client_id) / f"AY_{_safe_slug(ay)}"

    def _case_json(self, client_id: str, ay: str) -> Path:
        return self.case_dir(client_id, ay) / "case.json"

    def _atomic_write_json(self, path: Path, payload: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)

    def _sync_index(self, cf: CaseFile) -> None:
        with self._conn() as c:
            c.execute(
                """
                INSERT INTO cases (
                    client_id, assessment_year, client_label, issuer_name,
                    custodian_name, account_number, wp_ref, status, version,
                    prepared_by, reviewed_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(client_id, assessment_year) DO UPDATE SET
                    client_label=excluded.client_label,
                    issuer_name=excluded.issuer_name,
                    custodian_name=excluded.custodian_name,
                    account_number=excluded.account_number,
                    wp_ref=excluded.wp_ref,
                    status=excluded.status,
                    version=excluded.version,
                    prepared_by=excluded.prepared_by,
                    reviewed_by=excluded.reviewed_by,
                    updated_at=excluded.updated_at
                """,
                (
                    cf.client_id,
                    cf.assessment_year,
                    cf.client_label,
                    cf.data.entity.issuer_name,
                    cf.data.entity.custodian_name,
                    cf.data.entity.account_number,
                    cf.wp_ref,
                    cf.status.value,
                    cf.version,
                    cf.prepared_by,
                    cf.reviewed_by,
                    cf.updated_at.isoformat(),
                ),
            )

    def next_wp_ref(self, ay: str) -> str:
        bs = self.load_settings()
        if not bs.auto_wp_ref:
            return ""
        ckey = f"WP_{ay}"
        with self._conn() as c:
            row = c.execute("SELECT value FROM counters WHERE key=?", (ckey,)).fetchone()
            nxt = (row["value"] if row else 0) + 1
            c.execute(
                "INSERT INTO counters(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (ckey, nxt),
            )
        return f"{bs.wp_prefix}/{ay}/{nxt:03d}"

    def load_settings(self) -> BrandingSettings:
        if not self.settings_path.exists():
            return BrandingSettings()
        return BrandingSettings.model_validate_json(
            self.settings_path.read_text(encoding="utf-8")
        )

    def save_settings(self, bs: BrandingSettings) -> BrandingSettings:
        self._atomic_write_json(self.settings_path, bs.model_dump_json(indent=2))
        return bs

    def create_case(
        self,
        client_id: str,
        client_label: str,
        assessment_year: str,
        data: CanonicalCaseData,
        source_file: Optional[Path] = None,
        prepared_by: str = "",
        rolled_from_ay: Optional[str] = None,
    ) -> CaseFile:
        cdir = self.case_dir(client_id, assessment_year)
        if (cdir / "case.json").exists():
            raise FileExistsError(f"Case {client_id} / AY {assessment_year} already exists.")
        for sub in ("source_docs", "frozen_rates", "history", "exports"):
            (cdir / sub).mkdir(parents=True, exist_ok=True)
        src_name, src_hash = "", ""
        if source_file and Path(source_file).exists():
            sf = Path(source_file)
            dest = cdir / "source_docs" / sf.name
            shutil.copy2(sf, dest)
            src_name = sf.name
            src_hash = sha256_file(dest)

        rules = get_rules(assessment_year)
        cf = CaseFile(
            client_id=client_id,
            client_label=client_label,
            assessment_year=assessment_year,
            wp_ref=self.next_wp_ref(assessment_year),
            prepared_by=prepared_by,
            rolled_from_ay=rolled_from_ay,
            governing_act=rules.governing_act,
            source_filename=src_name,
            source_sha256=src_hash,
            data=data,
            audit_log=[
                AuditLogEntry(
                    timestamp=dt.datetime.now(),
                    action="CREATED" if not rolled_from_ay else f"ROLLED_FROM_{rolled_from_ay}",
                    actor=prepared_by,
                )
            ],
        )
        payload = cf.model_dump_json(indent=2)
        self._atomic_write_json(cdir / "case.json", payload)
        self._atomic_write_json(cdir / "history" / "v0001.json", payload)
        self._sync_index(cf)
        return cf

    def load_case(self, client_id: str, ay: str) -> CaseFile:
        p = self._case_json(client_id, ay)
        if not p.exists():
            raise FileNotFoundError(f"Case not found: {client_id} / AY {ay}")
        return CaseFile.model_validate_json(p.read_text(encoding="utf-8"))

    def list_cases(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM cases ORDER BY assessment_year DESC, updated_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def save_case(self, cf: CaseFile, expected_version: int, actor: str = "") -> CaseFile:
        curr = self.load_case(cf.client_id, cf.assessment_year)
        if curr.status == CaseStatus.LOCKED:
            raise CaseLockedError(
                f"Case {cf.client_id} AY {cf.assessment_year} is LOCKED. Unlock with a reason first."
            )
        if curr.version != expected_version:
            raise VersionConflictError(
                f"Version conflict: expected v{expected_version}, found v{curr.version}. Refresh first!"
            )
        cf.version = curr.version + 1
        cf.updated_at = dt.datetime.now()
        cf.audit_log.append(
            AuditLogEntry(timestamp=cf.updated_at, action="SAVED", actor=actor)
        )
        cdir = self.case_dir(cf.client_id, cf.assessment_year)
        payload = cf.model_dump_json(indent=2)
        self._atomic_write_json(cdir / "case.json", payload)
        self._atomic_write_json(cdir / "history" / f"v{cf.version:04d}.json", payload)
        self._sync_index(cf)
        return cf

    def lock_case(self, client_id: str, ay: str, actor: str = "") -> CaseFile:
        cf = self.load_case(client_id, ay)
        if cf.status == CaseStatus.LOCKED:
            return cf
        cf.status = CaseStatus.LOCKED
        cf.locked_at = dt.datetime.now()
        cf.version += 1
        cf.updated_at = cf.locked_at
        if actor and not cf.reviewed_by:
            cf.reviewed_by = actor
        cf.audit_log.append(
            AuditLogEntry(timestamp=cf.locked_at, action="LOCKED", actor=actor)
        )
        cdir = self.case_dir(client_id, ay)
        payload = cf.model_dump_json(indent=2)
        self._atomic_write_json(cdir / "case.json", payload)
        self._atomic_write_json(cdir / "history" / f"v{cf.version:04d}_LOCKED.json", payload)
        self._sync_index(cf)
        return cf

    def unlock_case(self, client_id: str, ay: str, actor: str, reason: str) -> CaseFile:
        if not reason.strip():
            raise ValueError("Unlock reason is mandatory for audit trail.")
        cf = self.load_case(client_id, ay)
        cf.status = CaseStatus.DRAFT
        cf.locked_at = None
        cf.version += 1
        cf.updated_at = dt.datetime.now()
        cf.audit_log.append(
            AuditLogEntry(
                timestamp=cf.updated_at, action="UNLOCKED", actor=actor, reason=reason.strip()
            )
        )
        cdir = self.case_dir(client_id, ay)
        payload = cf.model_dump_json(indent=2)
        self._atomic_write_json(cdir / "case.json", payload)
        self._atomic_write_json(cdir / "history" / f"v{cf.version:04d}_UNLOCKED.json", payload)
        self._sync_index(cf)
        return cf

    def roll_forward(
        self, client_id: str, from_ay: str, to_ay: str, actor: str = ""
    ) -> CaseFile:
        """Creates a brand-new isolated next-AY case carrying ONLY unsold lots & cash!

        Previous AY remains 100% untouched. Sold units are NEVER carried into next CY Table A3.
        """
        src = self.load_case(client_id, from_ay)
        src_rules = get_rules(from_ay)
        dst_rules = get_rules(to_ay)
        cy_end = src_rules.cy_end

        ledger = build_fifo_ledger(src.data, as_of_date=cy_end)
        new_txs: list[CanonicalTransaction] = []
        seq = 0
        # Carry opening cash as of 01-Jan of next CY
        carry_cash = sum(
            (t.cash_amount for t in src.data.transactions if t.tx_date <= cy_end),
            Decimal("0"),
        )
        if carry_cash != 0:
            seq += 1
            new_txs.append(
                CanonicalTransaction(
                    tx_id=f"CF{seq:04d}",
                    tx_date=dst_rules.cy_start,
                    tx_type=TxType.OPENING_CASH,
                    cash_amount=carry_cash,
                    notes=f"Rolled forward from {from_ay} closing ({cy_end.isoformat()})",
                )
            )
        # Carry ONLY unsold lots (preserving original acq_date & original Book Value!)
        cu: dict[str, Decimal] = {}
        cbv: dict[str, Decimal] = {}
        for lot in ledger.open_lots:
            seq += 1
            new_txs.append(
                CanonicalTransaction(
                    tx_id=f"CF{seq:04d}",
                    tx_date=lot.acq_date,
                    tx_type=TxType.OPENING_SHARES,
                    plan_bucket=lot.plan_bucket,
                    units=lot.rem_units,
                    unit_price=lot.unit_price,
                    book_value=lot.rem_bv,
                    notes=f"Carried from AY {from_ay} ({lot.lot_id})",
                )
            )
            bk = lot.plan_bucket.value
            cu[bk] = cu.get(bk, Decimal("0")) + lot.rem_units
            cbv[bk] = cbv.get(bk, Decimal("0")) + lot.rem_bv

        # Also preserve any post-CY-end transactions already known (e.g. Jan-Mar 2026 buys!)
        for t in src.data.transactions:
            if t.tx_date > cy_end and t.tx_type not in (TxType.OPENING_CASH, TxType.OPENING_SHARES):
                seq += 1
                copied = t.model_copy(update={"tx_id": f"CF{seq:04d}"})
                new_txs.append(copied)

        new_data = CanonicalCaseData(
            adapter_name=f"roll_forward:{from_ay}",
            entity=src.data.entity.model_copy(deep=True),
            transactions=new_txs,
            controls=StatementControlTotals(
                statement_start=dst_rules.cy_start,
                statement_end=dst_rules.cy_end,
                closing_units_by_bucket=cu,
                closing_bv_by_bucket=cbv,
                closing_cash=carry_cash,
            ),
            warnings=[
                f"Rolled forward from AY {from_ay}. Sold lots excluded; update transactions & controls with CY {dst_rules.cy_start.year} statement."
            ],
        )
        return self.create_case(
            client_id=client_id,
            client_label=src.client_label,
            assessment_year=to_ay,
            data=new_data,
            prepared_by=actor,
            rolled_from_ay=from_ay,
        )

    def export_bundle(self, client_id: str, ay: str, out_zip: Path) -> Path:
        """Winman-style portable single-file .zip bundle with SHA-256 manifest."""
        cdir = self.case_dir(client_id, ay)
        if not (cdir / "case.json").exists():
            raise FileNotFoundError(f"Case not found: {client_id} / AY {ay}")
        out_zip = Path(out_zip).resolve()
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temp file outside the archive walk & never include *.zip exports inside a bundle!
        tmp_zip = out_zip.with_suffix(".zip.tmp")
        manifest: dict[str, str] = {}
        try:
            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fp in sorted(cdir.rglob("*")):
                    if not fp.is_file():
                        continue
                    fp_res = fp.resolve()
                    if fp_res in (out_zip, tmp_zip.resolve()):
                        continue
                    if fp_res.suffix.lower() in (".zip", ".tmp"):
                        continue
                    rel = fp.relative_to(cdir).as_posix()
                    manifest[rel] = sha256_file(fp)
                    zf.write(fp, arcname=rel)
                zf.writestr("MANIFEST_SHA256.json", json.dumps(manifest, indent=2))
            os.replace(tmp_zip, out_zip)
        finally:
            tmp_zip.unlink(missing_ok=True)
        return out_zip

    def import_bundle(self, bundle_zip: Path, overwrite: bool = False) -> CaseFile:
        """Restores a portable .zip bundle & verifies SHA-256 checksums."""
        bundle_zip = Path(bundle_zip)
        with zipfile.ZipFile(bundle_zip, "r") as zf:
            names = set(zf.namelist())
            if "case.json" not in names or "MANIFEST_SHA256.json" not in names:
                raise ValueError("Invalid ForeignAssetDesk bundle (missing case.json or manifest).")
            manifest = json.loads(zf.read("MANIFEST_SHA256.json").decode("utf-8"))
            cf = CaseFile.model_validate_json(zf.read("case.json").decode("utf-8"))
            dest = self.case_dir(cf.client_id, cf.assessment_year)
            if dest.exists() and not overwrite:
                raise FileExistsError(
                    f"Case {cf.client_id} AY {cf.assessment_year} already exists locally."
                )
            if dest.exists():
                shutil.rmtree(dest)
            dest.mkdir(parents=True, exist_ok=True)
            dest_resolved = dest.resolve()
            for rel, expected_sha in manifest.items():
                target = (dest / Path(rel)).resolve()
                if not str(target).startswith(str(dest_resolved) + os.sep) and target != dest_resolved:
                    shutil.rmtree(dest)
                    raise ValueError(f"Unsafe path in bundle manifest: '{rel}'")
                target.parent.mkdir(parents=True, exist_ok=True)
                data = zf.read(rel)
                actual_sha = hashlib.sha256(data).hexdigest()
                if actual_sha != expected_sha:
                    shutil.rmtree(dest)
                    raise ValueError(f"Checksum mismatch for '{rel}' — bundle corrupted!")
                target.write_bytes(data)
        self._sync_index(cf)
        return cf
