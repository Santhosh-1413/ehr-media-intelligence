"""Task 1 unit tests — covers well beyond the required 3 cleaning edge cases."""

from __future__ import annotations

from datetime import date

from app.ingestion.cleaning import (
    clean_records,
    normalize_date,
    normalize_gender,
    normalize_mrn,
    split_name,
)


# --- Field-level normalizers ------------------------------------------------


class TestNormalizeDate:
    def test_various_formats_all_map_to_same_iso_date(self):
        expected = date(1968, 6, 15)
        for raw in ["06/15/1968", "1968-06-15", "19680615", "June 15, 1968", "15 Jun 1968"]:
            parsed, _ = normalize_date(raw)
            assert parsed == expected, raw

    def test_missing_date_returns_none(self):
        assert normalize_date("") == (None, "missing")
        assert normalize_date(None) == (None, "missing")

    def test_unparseable_date_is_flagged(self):
        parsed, note = normalize_date("not a date")
        assert parsed is None and note == "unparseable"


class TestNormalizeGender:
    def test_maps_common_codes(self):
        assert normalize_gender("M")[0] == "male"
        assert normalize_gender("male")[0] == "male"
        assert normalize_gender("1")[0] == "male"
        assert normalize_gender("F")[0] == "female"
        assert normalize_gender("female")[0] == "female"

    def test_missing_gender_fills_unknown_and_flags_change(self):
        value, changed = normalize_gender("")
        assert value == "unknown" and changed is True

    def test_unrecognized_code_is_unknown(self):
        assert normalize_gender("zzz")[0] == "unknown"


class TestNormalizeMrn:
    def test_prefix_and_padding_canonicalize_equally(self):
        assert normalize_mrn("MRN-000456") == "000456"
        assert normalize_mrn("456") == "000456"
        assert normalize_mrn("000456") == "000456"
        assert normalize_mrn("mrn_456") == "000456"


def test_split_name():
    assert split_name("John A. Smith") == ("John A.", "Smith", "John A. Smith")
    assert split_name("Cher") == (None, "Cher", "Cher")


# --- End-to-end cleaning edge cases (from the sample data set) ---------------


def _patient_by_mrn(patients, mrn):
    return next(p for p in patients if p.mrn == mrn)


def test_edge_case_duplicate_records_are_deduplicated(sample_ingest):
    """John Smith's discharge summary appears twice (JSON) -> one survives."""
    patients, audits = sample_ingest
    john = _patient_by_mrn(patients, "000123")
    discharge = [r for r in john.records if r.subtype == "discharge_summary"]
    assert len(discharge) == 1

    audit = next(a for a in audits if a.mrn == "000123")
    assert any(e.action == "deduplicated" for e in audit.entries)


def test_edge_case_inconsistent_mrn_formats_merge_one_patient(sample_ingest):
    """'456', 'MRN-000456', and CSV '000456' collapse into a single patient."""
    patients, audits = sample_ingest
    maria = _patient_by_mrn(patients, "000456")
    assert maria.full_name == "Maria Garcia"
    audit = next(a for a in audits if a.mrn == "000456")
    assert any(e.action == "normalized" and e.field == "mrn" for e in audit.entries)


def test_edge_case_conflicting_dob_resolved_by_majority(sample_ingest):
    """Robert Lee has DOB 1990 (x2) vs 1991 (x1) under the same MRN -> 1990 wins."""
    patients, audits = sample_ingest
    robert = _patient_by_mrn(patients, "000789")
    assert robert.birth_date == date(1990, 7, 22)
    audit = next(a for a in audits if a.mrn == "000789")
    assert any(e.action == "conflict_resolved" and e.field == "birth_date" for e in audit.entries)


def test_edge_case_missing_fields_get_audited_defaults(sample_ingest):
    """Jane Doe has no DOB and no gender in any source record."""
    patients, audits = sample_ingest
    jane = _patient_by_mrn(patients, "000321")
    assert jane.birth_date is None
    assert jane.gender == "unknown"
    audit = next(a for a in audits if a.mrn == "000321")
    fields = {(e.field, e.action) for e in audit.entries}
    assert ("birth_date", "filled_default") in fields
    assert ("gender", "filled_default") in fields


def test_edge_case_same_person_different_mrn_is_merged(sample_ingest):
    """Maria's stray MRN '000999' (same name + DOB) merges into '000456'."""
    patients, audits = sample_ingest
    assert not any(p.mrn == "000999" for p in patients)
    maria_audit = next(a for a in audits if a.mrn == "000456")
    assert any(e.action == "merged" for e in maria_audit.entries)


def test_dates_normalized_to_iso_in_records(sample_ingest):
    patients, audits = sample_ingest
    # Every record that has a date must carry a real date object (already ISO).
    for p in patients:
        for r in p.records:
            assert r.date is None or isinstance(r.date, date)
    # And at least one normalization was logged.
    assert any(
        e.field == "record.date" and e.action == "normalized"
        for a in audits for e in a.entries
    )


def test_clean_records_is_deterministic():
    raws = [
        {"source_format": "json", "record_id": "a", "mrn": "1", "patient_name": "A B",
         "dob": "2000-01-01", "sex": "M", "kind": "document", "subtype": "note",
         "title": "T", "date": "2020-01-01", "text": "hello", "observations": [], "conclusion": None},
    ]
    p1, _ = clean_records(raws)
    p2, _ = clean_records(raws)
    assert [p.model_dump() for p in p1] == [p.model_dump() for p in p2]
