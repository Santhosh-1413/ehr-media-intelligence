"""File-based (SQLite) store for FHIR Bundles and patient metadata (Task 2)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator, Optional

from app import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bundles (
    patient_id   TEXT PRIMARY KEY,
    mrn          TEXT NOT NULL,
    name         TEXT,
    birth_date   TEXT,
    gender       TEXT,
    record_count INTEGER DEFAULT 0,
    bundle_json  TEXT NOT NULL
);
"""


class BundleStore:
    """Thin SQLite wrapper for storing/retrieving per-patient FHIR bundles."""

    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path or config.BUNDLE_DB)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)

    def save(
        self,
        patient_id: str,
        mrn: str,
        name: str,
        birth_date: Optional[str],
        gender: str,
        bundle: dict[str, Any],
    ) -> None:
        self.conn.execute(
            """INSERT INTO bundles (patient_id, mrn, name, birth_date, gender, record_count, bundle_json)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(patient_id) DO UPDATE SET
                   mrn=excluded.mrn, name=excluded.name, birth_date=excluded.birth_date,
                   gender=excluded.gender, record_count=excluded.record_count,
                   bundle_json=excluded.bundle_json""",
            (
                patient_id,
                mrn,
                name,
                birth_date,
                gender,
                len(bundle.get("entry", []) or []),
                json.dumps(bundle),
            ),
        )
        self.conn.commit()

    def get(self, patient_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT bundle_json FROM bundles WHERE patient_id = ?", (patient_id,)
        ).fetchone()
        return json.loads(row["bundle_json"]) if row else None

    def get_meta(self, patient_id: str) -> Optional[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT patient_id, mrn, name, birth_date, gender, record_count FROM bundles WHERE patient_id = ?",
            (patient_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_patients(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT patient_id, mrn, name, birth_date, gender, record_count FROM bundles ORDER BY mrn"
        ).fetchall()
        return [dict(r) for r in rows]

    def iter_bundles(self) -> Iterator[tuple[str, dict[str, Any]]]:
        for row in self.conn.execute("SELECT patient_id, bundle_json FROM bundles ORDER BY patient_id"):
            yield row["patient_id"], json.loads(row["bundle_json"])

    def count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) AS n FROM bundles").fetchone()["n"]

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "BundleStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
