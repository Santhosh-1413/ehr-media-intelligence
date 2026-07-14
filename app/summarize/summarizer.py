"""Build structured clinical summaries from canonical patients (Task 3).

Design: the four required structured fields (chief concern, key diagnoses, recent
media, flagged anomalies) are extracted **deterministically** from the patient's
records so they are grounded and reproducible. The free-text ``narrative`` is then
written by the LLM (if available) or a template fallback. This keeps the
clinically load-bearing facts out of the model's hands while still producing a
fluent, human-readable summary.
"""

from __future__ import annotations

import hashlib
import re
from typing import Iterable

from app import config
from app.models import CanonicalPatient, MediaRecord, PatientSummary
from app.summarize import llm, prompts

# Keyword -> canonical diagnosis label. Deliberately small + general.
_DIAGNOSIS_TERMS: list[tuple[str, list[str]]] = [
    ("NSTEMI / acute coronary syndrome", ["nstemi", "acute coronary", "myocardial infarction"]),
    ("Coronary artery disease", ["pci", "drug-eluting stent", "coronary artery disease"]),
    ("Type 2 diabetes mellitus", ["type 2 diabetes", "diabetes mellitus", "glycemic", "hba1c"]),
    ("Diabetic retinopathy", ["retinopathy"]),
    ("Community-acquired pneumonia", ["pneumonia"]),
    ("Pulmonary nodule", ["pulmonary nodule", "noncalcified nodule", "lung nodule"]),
    ("Colorectal adenocarcinoma", ["colorectal", "rectal mass", "adenocarcinoma", "rectal bleeding"]),
    ("Urinary tract infection", ["urinary tract infection", "dysuria", "urinalysis"]),
    ("Hypoglycemia", ["hypoglycemia"]),
]

_IMAGING_HINTS = ("imaging", "radiolog", "x-ray", "xray", "ct ", "ct chest", "mri", "pet",
                  "oct", "ultrasound", "scan")
_ANOMALY_HINTS = ("incidental", "nodule", "recommend follow-up", "hypermetabolic",
                  "flagged", "abnormal", "mass")


def record_hash(patient: CanonicalPatient) -> str:
    """Stable hash of a patient's clinical content (drives cache invalidation)."""
    return hashlib.sha256(patient.model_dump_json().encode("utf-8")).hexdigest()[:16]


def _all_text(patient: CanonicalPatient) -> str:
    return "\n".join(r.searchable_text for r in patient.records).lower()


def _chief_concern(patient: CanonicalPatient) -> str:
    for rec in patient.records:
        m = re.search(r"chief (?:concern|complaint)[:\s]+(.+?)(?:\.|\n|$)", rec.text, re.I)
        if m:
            return m.group(1).strip()
    # Fall back to the earliest document's title.
    docs = [r for r in patient.records if r.kind == "document"]
    if docs:
        return f"Documented in {docs[0].title}"
    return "Not explicitly documented"


def _key_diagnoses(patient: CanonicalPatient) -> list[str]:
    text = _all_text(patient)
    found = [label for label, kws in _DIAGNOSIS_TERMS if any(k in text for k in kws)]
    return found


def _is_media(rec: MediaRecord) -> bool:
    if rec.kind == "diagnostic":
        return True
    hay = f"{rec.subtype} {rec.title}".lower()
    return any(h in hay for h in _IMAGING_HINTS)


def _recent_media(patient: CanonicalPatient, limit: int = 4) -> list[str]:
    media = [r for r in patient.records if _is_media(r)]
    media.sort(key=lambda r: (r.date is not None, r.date), reverse=True)
    out = []
    for r in media[:limit]:
        d = r.date.isoformat() if r.date else "date unknown"
        kind = "lab" if r.kind == "diagnostic" else "imaging"
        out.append(f"{r.title} ({kind}, {d})")
    return out


def _flagged_anomalies(patient: CanonicalPatient) -> list[str]:
    anomalies: list[str] = []
    for rec in patient.records:
        for obs in rec.observations:
            if obs.is_abnormal:
                unit = f" {obs.unit}" if obs.unit else ""
                anomalies.append(f"{obs.name} {obs.value}{unit} [{obs.flag}] ({rec.title})")
        for sentence in re.split(r"(?<=[.])\s+", rec.text):
            low = sentence.lower()
            if any(h in low for h in _ANOMALY_HINTS):
                anomalies.append(sentence.strip())
                break
    # De-duplicate preserving order.
    seen: set[str] = set()
    unique = []
    for a in anomalies:
        if a not in seen:
            seen.add(a)
            unique.append(a)
    return unique


def _context_text(patient: CanonicalPatient, structured: dict) -> str:
    lines = [
        f"Patient: {patient.full_name} (MRN {patient.mrn})",
        f"Gender: {patient.gender}; DOB: {patient.birth_date or 'unknown'}",
        f"Chief concern: {structured['chief_concern']}",
        f"Key diagnoses: {', '.join(structured['key_diagnoses']) or 'none identified'}",
        f"Recent media: {'; '.join(structured['recent_media']) or 'none'}",
        f"Flagged anomalies: {'; '.join(structured['flagged_anomalies']) or 'none'}",
        "",
        "Records:",
    ]
    for rec in patient.records:
        d = rec.date.isoformat() if rec.date else "date unknown"
        lines.append(f"- [{d}] {rec.title} ({rec.subtype}): {rec.text or rec.conclusion or ''}".strip())
    return "\n".join(lines)


def _truncate_words(text: str, limit: int) -> tuple[str, int]:
    words = text.split()
    if len(words) <= limit:
        return text.strip(), len(words)
    return " ".join(words[:limit]).rstrip(".,;") + " …", limit


def _fallback_narrative(patient: CanonicalPatient, s: dict) -> str:
    parts = [f"{patient.full_name} (MRN {patient.mrn})"]
    if patient.gender != "unknown" or patient.birth_date:
        demo = ", ".join(
            x for x in [patient.gender if patient.gender != "unknown" else "",
                        f"DOB {patient.birth_date}" if patient.birth_date else ""] if x
        )
        parts[0] += f", {demo}" if demo else ""
    parts.append(f"presents with {s['chief_concern'].lower()}.")
    if s["key_diagnoses"]:
        parts.append("Key diagnoses include " + ", ".join(s["key_diagnoses"]) + ".")
    if s["recent_media"]:
        parts.append("Recent media records: " + "; ".join(s["recent_media"]) + ".")
    if s["flagged_anomalies"]:
        parts.append("Flagged anomalies: " + "; ".join(s["flagged_anomalies"][:3]) + ".")
    else:
        parts.append("No anomalies were flagged in the available records.")
    return " ".join(parts)


def summarize_patient(
    patient: CanonicalPatient,
    *,
    cache=None,
    use_llm: bool | None = None,
) -> PatientSummary:
    """Return a PatientSummary, using the cache and LLM/fallback as configured."""
    rhash = record_hash(patient)
    if cache is not None:
        cached = cache.get(patient.patient_id, rhash)
        if cached is not None:
            return cached

    structured = {
        "chief_concern": _chief_concern(patient),
        "key_diagnoses": _key_diagnoses(patient),
        "recent_media": _recent_media(patient),
        "flagged_anomalies": _flagged_anomalies(patient),
    }

    want_llm = config.USE_LLM if use_llm is None else use_llm
    narrative = None
    generated_by = "fallback"
    if want_llm:
        text = llm.generate_summary_text(
            prompts.SYSTEM_PROMPT, prompts.build_user_prompt(_context_text(patient, structured))
        )
        if text:
            narrative = text
            generated_by = f"llm:{config.LLM_MODEL}"

    if narrative is None:
        narrative = _fallback_narrative(patient, structured)

    narrative, wc = _truncate_words(narrative, config.SUMMARY_WORD_LIMIT)

    summary = PatientSummary(
        patient_id=patient.patient_id,
        mrn=patient.mrn,
        patient_name=patient.full_name,
        chief_concern=structured["chief_concern"],
        key_diagnoses=structured["key_diagnoses"],
        recent_media=structured["recent_media"],
        flagged_anomalies=structured["flagged_anomalies"],
        narrative=narrative,
        word_count=wc,
        generated_by=generated_by,
        record_hash=rhash,
        disclaimer=config.DISCLAIMER,
    )
    if cache is not None:
        cache.set(summary)
    return summary
