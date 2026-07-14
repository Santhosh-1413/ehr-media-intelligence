"""Assemble a per-patient FHIR R4B Bundle (type=collection)."""

from __future__ import annotations

from fhir.resources.R4B.bundle import Bundle, BundleEntry
from fhir.resources.R4B.resource import Resource

from app.fhir import mapping
from app.models import CanonicalPatient

BASE_URL = "http://ehr.local/fhir"


def _entry(resource: Resource) -> BundleEntry:
    rtype = resource.get_resource_type()
    return BundleEntry(fullUrl=f"{BASE_URL}/{rtype}/{resource.id}", resource=resource)


def build_bundle(patient: CanonicalPatient) -> Bundle:
    """Build a collection Bundle with Patient, Encounter, and one resource per record."""
    resources: list[Resource] = [mapping.to_patient(patient), mapping.to_encounter(patient)]

    for rec in patient.records:
        if rec.kind == "diagnostic":
            report, observations = mapping.to_diagnostic_report(patient, rec)
            resources.append(report)
            resources.extend(observations)
        else:
            resources.append(mapping.to_document_reference(patient, rec))

    return Bundle(type="collection", entry=[_entry(r) for r in resources])


def build_bundle_dict(patient: CanonicalPatient) -> dict:
    """Bundle as a plain JSON-serializable dict."""
    return build_bundle(patient).model_dump(mode="json", exclude_none=True)
