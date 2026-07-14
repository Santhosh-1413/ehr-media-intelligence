"""SQLite cache for AI summaries, keyed by patient id + record hash (Task 3).

Re-running the pipeline on unchanged data returns the cached summary instead of
calling the LLM again. Changing a patient's records changes the hash -> a miss.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

from app import config
from app.models import PatientSummary

_SCHEMA = """
CREATE TABLE IF NOT EXISTS summaries (
    cache_key    TEXT PRIMARY KEY,
    patient_id   TEXT NOT NULL,
    record_hash  TEXT NOT NULL,
    generated_by TEXT,
    summary_json TEXT NOT NULL
);
"""


def _key(patient_id: str, record_hash: str) -> str:
    return f"{patient_id}:{record_hash}"


class SummaryCache:
    def __init__(self, db_path: Path | str | None = None):
        self.db_path = Path(db_path or config.SUMMARY_CACHE_DB)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)

    def get(self, patient_id: str, record_hash: str) -> Optional[PatientSummary]:
        row = self.conn.execute(
            "SELECT summary_json FROM summaries WHERE cache_key = ?",
            (_key(patient_id, record_hash),),
        ).fetchone()
        return PatientSummary.model_validate_json(row["summary_json"]) if row else None

    def set(self, summary: PatientSummary) -> None:
        self.conn.execute(
            """INSERT INTO summaries (cache_key, patient_id, record_hash, generated_by, summary_json)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(cache_key) DO UPDATE SET
                   generated_by=excluded.generated_by, summary_json=excluded.summary_json""",
            (
                _key(summary.patient_id, summary.record_hash),
                summary.patient_id,
                summary.record_hash,
                summary.generated_by,
                summary.model_dump_json(),
            ),
        )
        self.conn.commit()

    def all_summaries(self) -> list[PatientSummary]:
        rows = self.conn.execute("SELECT summary_json FROM summaries ORDER BY patient_id").fetchall()
        return [PatientSummary.model_validate_json(r["summary_json"]) for r in rows]

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "SummaryCache":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
