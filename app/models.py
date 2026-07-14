"""Canonical intermediate representation (IR) + audit log.

This is the clean, validated schema that Task 1 (ingestion/cleaning) produces and
Task 2 (FHIR mapping) consumes. Keeping a provider-neutral IR between "messy input"
and "FHIR output" means the cleaning rules and the FHIR mapping can evolve
independently, and every transformation is recorded in an :class:`AuditLog`.
"""

from __future__ import annotations

import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

# --- Canonical vocabularies -------------------------------------------------

Gender = Literal["male", "female", "other", "unknown"]

# How a media record maps to FHIR. "document" -> DocumentReference,
# "diagnostic" -> DiagnosticReport (labs/imaging).
RecordKind = Literal["document", "diagnostic"]

SourceFormat = Literal["json", "csv", "text"]


# --- Audit log --------------------------------------------------------------


class AuditEntry(BaseModel):
    """A single change made while cleaning one patient's data."""

    field: str
    action: Literal[
        "normalized",
        "filled_default",
        "deduplicated",
        "conflict_resolved",
        "merged",
        "flagged",
        "dropped",
    ]
    before: Any = None
    after: Any = None
    note: str = ""
    record_id: Optional[str] = None


class AuditLog(BaseModel):
    """Per-patient log of every cleaning decision (Task 1 deliverable)."""

    patient_id: str
    mrn: str
    entries: list[AuditEntry] = Field(default_factory=list)

    def add(
        self,
        field: str,
        action: str,
        before: Any = None,
        after: Any = None,
        note: str = "",
        record_id: Optional[str] = None,
    ) -> None:
        self.entries.append(
            AuditEntry(
                field=field,
                action=action,  # type: ignore[arg-type]
                before=before,
                after=after,
                note=note,
                record_id=record_id,
            )
        )

    def __len__(self) -> int:  # convenience for tests/reports
        return len(self.entries)


# --- Clinical content -------------------------------------------------------


class Observation(BaseModel):
    """A single structured result within a diagnostic report (e.g. a lab value)."""

    name: str
    value: str
    unit: Optional[str] = None
    # Interpretation flag: H(igh), L(ow), A(bnormal), or None for normal.
    flag: Optional[str] = None

    @property
    def is_abnormal(self) -> bool:
        return bool(self.flag) and self.flag.upper() in {"H", "L", "A", "AA", "HH", "LL"}


class MediaRecord(BaseModel):
    """One unstructured/semi-structured media record (note, lab, imaging, etc.)."""

    record_id: str
    kind: RecordKind
    # Human-facing subtype, e.g. "discharge_summary", "imaging_note", "lab_panel".
    subtype: str
    title: str
    date: Optional[datetime.date] = None
    text: str = ""
    source_format: SourceFormat
    observations: list[Observation] = Field(default_factory=list)
    conclusion: Optional[str] = None

    @property
    def searchable_text(self) -> str:
        """Concatenated text used for embeddings/search."""
        parts = [self.title, self.text or ""]
        for obs in self.observations:
            flag = f" [{obs.flag}]" if obs.flag else ""
            unit = f" {obs.unit}" if obs.unit else ""
            parts.append(f"{obs.name}: {obs.value}{unit}{flag}")
        if self.conclusion:
            parts.append(f"Conclusion: {self.conclusion}")
        return "\n".join(p for p in parts if p).strip()


class CanonicalPatient(BaseModel):
    """A de-duplicated, normalized patient with all associated media records."""

    patient_id: str
    mrn: str
    given_name: Optional[str] = None
    family_name: Optional[str] = None
    full_name: str
    birth_date: Optional[datetime.date] = None
    gender: Gender = "unknown"
    records: list[MediaRecord] = Field(default_factory=list)

    @property
    def display_name(self) -> str:
        return self.full_name or " ".join(
            p for p in [self.given_name, self.family_name] if p
        ) or f"Patient {self.mrn}"


# --- AI summary (Task 3) ----------------------------------------------------


class PatientSummary(BaseModel):
    """Structured, AI-assisted clinical summary for one patient."""

    patient_id: str
    mrn: str
    patient_name: str
    chief_concern: str
    key_diagnoses: list[str] = Field(default_factory=list)
    recent_media: list[str] = Field(default_factory=list)
    flagged_anomalies: list[str] = Field(default_factory=list)
    narrative: str
    word_count: int = 0
    generated_by: str = "fallback"  # "llm:<model>" or "fallback"
    record_hash: str = ""
    disclaimer: str = ""
