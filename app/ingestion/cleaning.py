"""Cleaning & normalization (Task 1).

Turns loosely-typed raw records into validated :class:`CanonicalPatient` models,
recording every change in a per-patient :class:`AuditLog`. Handles the required
data-quality issues:

* missing fields            -> audited defaults (gender=unknown, birth_date=None)
* inconsistent date formats -> ISO 8601 (dateutil, US month-first preference)
* inconsistent MRN formats  -> canonical zero-padded digits
* duplicate records         -> deduplicated by (kind, title, date, text hash)
* conflicting identifiers   -> same MRN w/ differing DOB resolved by majority;
                               same person under different MRNs merged.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from datetime import date
from typing import Any, Optional

from dateutil import parser as date_parser

from app.models import AuditLog, CanonicalPatient, MediaRecord, Observation

# --- Field-level normalizers (pure, unit-testable) --------------------------

_GENDER_MAP = {
    "m": "male", "male": "male", "1": "male", "man": "male", "boy": "male",
    "f": "female", "female": "female", "2": "female", "woman": "female", "girl": "female",
    "o": "other", "other": "other", "x": "other", "nonbinary": "other",
    "u": "unknown", "unknown": "unknown", "unk": "unknown",
}


def normalize_gender(raw: Any) -> tuple[str, bool]:
    """Return (canonical gender, changed?). Empty/unknown -> 'unknown'."""
    key = str(raw or "").strip().lower()
    if not key:
        return "unknown", True  # filled default from a missing value
    value = _GENDER_MAP.get(key, "unknown")
    return value, value != key


def normalize_mrn(raw: Any) -> str:
    """Canonicalize an MRN: drop an 'MRN' prefix/separators, upper-case, and
    zero-pad purely-numeric IDs to 6 digits so '456' == 'MRN-000456'."""
    s = str(raw or "").strip().upper()
    s = re.sub(r"^MRN[\s\-_:#]*", "", s)
    s = re.sub(r"[\s\-_:#]", "", s)
    if s.isdigit():
        s = s.zfill(6)
    return s


def normalize_date(raw: Any) -> tuple[Optional[date], str]:
    """Parse many date formats to a ``date``. Returns (date|None, note)."""
    s = str(raw or "").strip()
    if not s:
        return None, "missing"
    # Compact YYYYMMDD.
    if s.isdigit() and len(s) == 8:
        try:
            return date(int(s[:4]), int(s[4:6]), int(s[6:8])), "compact"
        except ValueError:
            pass
    # dateutil handles ISO, slashes, and month names. Prefer US month-first,
    # then retry day-first for the ambiguous slash cases.
    for dayfirst in (False, True):
        try:
            return date_parser.parse(s, dayfirst=dayfirst).date(), "parsed"
        except (ValueError, OverflowError):
            continue
    return None, "unparseable"


def split_name(raw: Any) -> tuple[Optional[str], Optional[str], str]:
    """Split a display name into (given, family, full). Naive last-token = family."""
    full = re.sub(r"\s+", " ", str(raw or "").strip())
    if not full:
        return None, None, ""
    parts = full.split(" ")
    if len(parts) == 1:
        return None, parts[0], full
    return " ".join(parts[:-1]), parts[-1], full


def _text_hash(text: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", (text or "").strip().lower()).encode()).hexdigest()


# --- Record + patient assembly ---------------------------------------------


def _to_media(raw: dict[str, Any]) -> tuple[MediaRecord, str]:
    """Build a MediaRecord from a raw dict; return (record, date_note)."""
    rec_date, date_note = normalize_date(raw.get("date"))
    observations = [
        Observation(
            name=o.get("name", ""),
            value=str(o.get("value", "")),
            unit=o.get("unit"),
            flag=o.get("flag"),
        )
        for o in raw.get("observations", [])
    ]
    media = MediaRecord(
        record_id=raw.get("record_id", ""),
        kind=raw.get("kind", "document"),
        subtype=raw.get("subtype", "note"),
        title=raw.get("title", "") or raw.get("subtype", "Record"),
        date=rec_date,
        text=raw.get("text", ""),
        source_format=raw.get("source_format", "json"),
        observations=observations,
        conclusion=raw.get("conclusion"),
    )
    return media, date_note


def _union_find_merge(by_mrn: dict[str, list], entries: list[dict]) -> dict[str, str]:
    """Union MRNs that belong to the same person (same family name + DOB).

    Returns a map from every MRN to its canonical MRN (the one with the most
    records in the merged component; ties broken lexicographically).
    """
    parent = {m: m for m in by_mrn}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    identity: dict[tuple[str, str], set[str]] = defaultdict(set)
    for e in entries:
        if e["family"] and e["birth_date"]:
            identity[(e["family"].lower(), e["birth_date"].isoformat())].add(e["mrn"])
    for mrns in identity.values():
        mrns = list(mrns)
        for other in mrns[1:]:
            union(mrns[0], other)

    # Choose canonical MRN per component.
    components: dict[str, list[str]] = defaultdict(list)
    for m in by_mrn:
        components[find(m)].append(m)
    canonical: dict[str, str] = {}
    for members in components.values():
        best = sorted(members, key=lambda m: (-len(by_mrn[m]), m))[0]
        for m in members:
            canonical[m] = best
    return canonical


def clean_records(raws: list[dict[str, Any]]) -> tuple[list[CanonicalPatient], list[AuditLog]]:
    """Clean raw records into canonical patients + per-patient audit logs."""
    # Phase A: normalize every raw record independently.
    entries: list[dict[str, Any]] = []
    for raw in raws:
        mrn = normalize_mrn(raw.get("mrn"))
        if not mrn:
            continue  # cannot attribute a record without any identifier
        given, family, full = split_name(raw.get("patient_name"))
        birth_date, dob_note = normalize_date(raw.get("dob"))
        gender, gender_changed = normalize_gender(raw.get("sex"))
        media, date_note = _to_media(raw)
        entries.append(
            {
                "raw_mrn": str(raw.get("mrn", "")),
                "mrn": mrn,
                "given": given,
                "family": family,
                "full": full,
                "raw_dob": str(raw.get("dob", "") or ""),
                "birth_date": birth_date,
                "dob_note": dob_note,
                "raw_sex": str(raw.get("sex", "") or ""),
                "gender": gender,
                "gender_changed": gender_changed,
                "raw_date": str(raw.get("date", "") or ""),
                "date_note": date_note,
                "media": media,
            }
        )

    # Phase B: group by MRN, then merge MRNs that are the same person.
    by_mrn: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        by_mrn[e["mrn"]].append(e)
    canonical_map = _union_find_merge(by_mrn, entries)

    grouped: dict[str, list[dict]] = defaultdict(list)
    for mrn, es in by_mrn.items():
        grouped[canonical_map[mrn]].extend(es)

    patients: list[CanonicalPatient] = []
    audits: list[AuditLog] = []

    for canon_mrn, es in sorted(grouped.items()):
        audit = AuditLog(patient_id=canon_mrn, mrn=canon_mrn)

        # -- MRN normalization / merge auditing --
        raw_forms = sorted({e["raw_mrn"] for e in es if e["raw_mrn"]})
        for rf in raw_forms:
            if normalize_mrn(rf) != rf:
                audit.add("mrn", "normalized", before=rf, after=normalize_mrn(rf),
                          note="MRN reformatted to canonical zero-padded digits")
        source_mrns = sorted({e["mrn"] for e in es})
        if len(source_mrns) > 1:
            merged_away = [m for m in source_mrns if m != canon_mrn]
            audit.add("mrn", "merged", before=source_mrns, after=canon_mrn,
                      note=f"Records under {merged_away} matched this patient by "
                           f"name + DOB and were merged")

        # -- Demographics: names --
        full_names = [e["full"] for e in es if e["full"]]
        full_name = Counter(full_names).most_common(1)[0][0] if full_names else f"Patient {canon_mrn}"
        given = next((e["given"] for e in es if e["full"] == full_name), None)
        family = next((e["family"] for e in es if e["full"] == full_name), None)

        # -- Demographics: birth date (conflict resolution by majority) --
        dobs = [e["birth_date"] for e in es if e["birth_date"]]
        distinct_dobs = sorted({d.isoformat() for d in dobs})
        if dobs:
            birth_date = Counter(dobs).most_common(1)[0][0]
            if len(distinct_dobs) > 1:
                audit.add("birth_date", "conflict_resolved", before=distinct_dobs,
                          after=birth_date.isoformat(),
                          note="Conflicting DOBs for the same MRN; kept the majority value")
        else:
            birth_date = None
            audit.add("birth_date", "filled_default", before=None, after=None,
                      note="No parseable DOB in any source record")

        # -- Demographics: gender --
        genders = [e["gender"] for e in es if e["gender"] != "unknown"]
        if genders:
            gender = Counter(genders).most_common(1)[0][0]
            if len({e["gender"] for e in es}) > 1 and "unknown" in {e["gender"] for e in es}:
                audit.add("gender", "filled_default", after=gender,
                          note="Some records missing gender; used the known value")
            elif len(set(genders)) > 1:
                audit.add("gender", "conflict_resolved", before=sorted(set(genders)),
                          after=gender, note="Conflicting gender codes; kept the majority")
        else:
            gender = "unknown"
            audit.add("gender", "filled_default", after="unknown",
                      note="No gender present in any source record")

        # -- Per-record date normalization notes --
        for e in es:
            if e["raw_date"] and e["media"].date and e["date_note"] in {"parsed", "compact"}:
                iso = e["media"].date.isoformat()
                if e["raw_date"] != iso:
                    audit.add("record.date", "normalized", before=e["raw_date"], after=iso,
                              note="Date normalized to ISO 8601", record_id=e["media"].record_id)
            elif e["raw_date"] and e["date_note"] == "unparseable":
                audit.add("record.date", "flagged", before=e["raw_date"], after=None,
                          note="Unparseable date left empty", record_id=e["media"].record_id)

        # -- Deduplicate records --
        seen: dict[tuple, str] = {}
        records: list[MediaRecord] = []
        for e in es:
            m = e["media"]
            key = (m.kind, m.title.strip().lower(),
                   m.date.isoformat() if m.date else "", _text_hash(m.searchable_text))
            if key in seen:
                audit.add("record", "deduplicated", before=m.record_id, after=seen[key],
                          note="Exact duplicate media record dropped", record_id=m.record_id)
                continue
            seen[key] = m.record_id
            records.append(m)

        records.sort(key=lambda r: (r.date or date.min, r.record_id))
        patients.append(
            CanonicalPatient(
                patient_id=canon_mrn,
                mrn=canon_mrn,
                given_name=given,
                family_name=family,
                full_name=full_name,
                birth_date=birth_date,
                gender=gender,  # type: ignore[arg-type]
                records=records,
            )
        )
        audits.append(audit)

    patients.sort(key=lambda p: p.mrn)
    audits.sort(key=lambda a: a.mrn)
    return patients, audits
