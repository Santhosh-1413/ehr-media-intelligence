"""Orchestrates Task 1: load heterogeneous sources -> clean -> canonical patients."""

from __future__ import annotations

from pathlib import Path

from app import config
from app.ingestion import loaders
from app.ingestion.cleaning import clean_records
from app.models import AuditLog, CanonicalPatient


def ingest_samples() -> tuple[list[CanonicalPatient], list[AuditLog]]:
    """Ingest the bundled sample data set."""
    return ingest(
        json_path=config.SAMPLE_DIR / "ehr_export.json",
        csv_path=config.SAMPLE_DIR / "lab_results.csv",
        text_path=config.SAMPLE_DIR / "scanned_notes.txt",
    )


def ingest(
    json_path: str | Path,
    csv_path: str | Path,
    text_path: str | Path,
) -> tuple[list[CanonicalPatient], list[AuditLog]]:
    """Load all three formats and clean them into canonical patients + audit logs."""
    raws = loaders.load_all(json_path, csv_path, text_path)
    return clean_records(raws)
