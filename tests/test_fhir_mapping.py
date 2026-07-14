"""Task 2 tests — FHIR R4B mapping, references, validation, and storage."""

from __future__ import annotations

from app.fhir import validation
from app.fhir.bundle import build_bundle, build_bundle_dict
from app.fhir.mapping import encounter_id, patient_id
from app.fhir.store import BundleStore


def _resources_by_type(bundle_dict: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for entry in bundle_dict["entry"]:
        res = entry["resource"]
        out.setdefault(res["resourceType"], []).append(res)
    return out


def test_all_sample_bundles_validate(sample_patients):
    bundles = {p.patient_id: build_bundle_dict(p) for p in sample_patients}
    report = validation.validate_bundles(bundles)
    assert report["invalid_bundles"] == 0, validation.format_report(report)
    assert report["total_errors"] == 0


def test_at_least_three_resource_types(sample_patients):
    # Use a patient that has both a document and a diagnostic report.
    john = next(p for p in sample_patients if p.mrn == "000123")
    by_type = _resources_by_type(build_bundle_dict(john))
    assert {"Patient", "DocumentReference", "DiagnosticReport"} <= set(by_type)


def test_patient_resource_fields(sample_patients):
    john = next(p for p in sample_patients if p.mrn == "000123")
    patient = _resources_by_type(build_bundle_dict(john))["Patient"][0]
    assert patient["identifier"][0]["value"] == "000123"
    assert patient["gender"] == "male"
    assert patient["birthDate"] == "1968-06-15"


def test_references_are_correct(sample_patients):
    john = next(p for p in sample_patients if p.mrn == "000123")
    by_type = _resources_by_type(build_bundle_dict(john))
    expected_subject = f"Patient/{patient_id(john)}"
    expected_encounter = f"Encounter/{encounter_id(john)}"

    for doc in by_type["DocumentReference"]:
        assert doc["subject"]["reference"] == expected_subject
        assert doc["context"]["encounter"][0]["reference"] == expected_encounter

    for report in by_type["DiagnosticReport"]:
        assert report["subject"]["reference"] == expected_subject
        assert report["encounter"]["reference"] == expected_encounter


def test_diagnostic_report_result_references_resolve(sample_patients):
    john = next(p for p in sample_patients if p.mrn == "000123")
    by_type = _resources_by_type(build_bundle_dict(john))
    obs_ids = {f"Observation/{o['id']}" for o in by_type.get("Observation", [])}
    for report in by_type["DiagnosticReport"]:
        for ref in report.get("result", []):
            assert ref["reference"] in obs_ids


def test_abnormal_labs_get_interpretation(sample_patients):
    john = next(p for p in sample_patients if p.mrn == "000123")
    observations = _resources_by_type(build_bundle_dict(john)).get("Observation", [])
    ldl = next(o for o in observations if o["code"]["text"] == "LDL")
    assert ldl["interpretation"][0]["coding"][0]["code"] == "H"


def test_bundle_object_is_collection(sample_patients):
    bundle = build_bundle(sample_patients[0])
    assert bundle.type == "collection"
    assert len(bundle.entry) >= 2  # at least Patient + Encounter


def test_store_roundtrip(tmp_path, sample_patients):
    store = BundleStore(tmp_path / "bundles.sqlite")
    john = next(p for p in sample_patients if p.mrn == "000123")
    bundle = build_bundle_dict(john)
    store.save(john.patient_id, john.mrn, john.full_name,
               john.birth_date.isoformat(), john.gender, bundle)
    assert store.count() == 1
    assert store.get(john.patient_id) == bundle
    meta = store.get_meta(john.patient_id)
    assert meta["name"] == "John A. Smith"
    store.close()
